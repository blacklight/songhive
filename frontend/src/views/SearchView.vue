<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useRoute, useRouter } from "vue-router";

import {
  searchPreview,
  searchProviders,
  type ProviderSearchGroup,
  type SearchEntity,
  type SearchResultItem,
  type SearchResultSection,
} from "@/api/search";
import { importExternalEntity } from "@/api/externalLibraries";
import { remoteLookup } from "@/api/remote";
import { getApiErrorMessage } from "@/api/client";
import {
  SEARCH_ENTITIES,
  useSearchSections,
  type SearchSectionEntity,
} from "@/composables/useSearchSections";

import AppButton from "@/components/ui/AppButton.vue";
import AppPagination from "@/components/ui/AppPagination.vue";
import SearchBar from "@/components/ui/SearchBar.vue";
import SortControl from "@/components/ui/SortControl.vue";

import AlbumCard from "@/components/library/AlbumCard.vue";
import ArtistCard from "@/components/library/ArtistCard.vue";
import LibraryCard from "@/components/library/LibraryCard.vue";
import PlaylistCard from "@/components/library/PlaylistCard.vue";
import UserLink from "@/components/user/UserLink.vue";

const { t } = useI18n();
const route = useRoute();
const router = useRouter();

const {
  query,
  activeEntities,
  sections,
  entityConfig,
  resetSection,
  searchAll,
  searchSection,
  setPage,
  setSort,
  retry,
} = useSearchSections();

const hasSearched = ref(false);

// A pasted URL is a direct entity lookup, not a text query: ``/search``
// resolves it to the single referenced entity's section. Per-entity lists
// and the cached remote section stay off; provider libraries still get
// the query so providers that resolve their own URLs (e.g. YouTube) can
// surface the entity.
const isUrlQuery = computed(() => /^https?:\/\/\S+$/i.test(query.value.trim()));
const directSections = ref<SearchResultSection[]>([]);
const directBusy = ref(false);
const directItems = computed(() =>
  directSections.value.flatMap((section) => section.items),
);
const populatedDirectSections = computed(() =>
  directSections.value.filter((section) => section.items.length),
);

// Remote discovery: the aggregate endpoint's ``remote`` section only ever
// returns cached objects (no network fetch); the explicit lookup action —
// a "See on the Fediverse" suggestion entry offered for handle/URL-shaped
// queries when the policy allows it — goes through ``/remote/lookup``.
const remoteSection = ref<SearchResultSection | null>(null);
const remoteAvailable = ref(false);
const remoteLookupBusy = ref(false);
const remoteLookupError = ref<string | null>(null);

// External-provider search: fetched alongside local search but rendered as
// its own grouped sections — a slow provider can never delay local results.
const providerGroups = ref<ProviderSearchGroup[]>([]);
const providerLoading = ref(false);
const providerAdded = ref<Record<string, string>>({});
const providerImportError = ref<Record<string, string>>({});

// For URL queries empty provider groups are noise — a provider either
// resolves the URL or has nothing to say about it.
const displayedProviderGroups = computed(() =>
  isUrlQuery.value
    ? providerGroups.value.filter(
        (group) => group.results.length || group.error,
      )
    : providerGroups.value,
);
const providerHasResults = computed(() =>
  displayedProviderGroups.value.some((group) => group.results.length),
);

function runProviderSearch(term: string) {
  providerLoading.value = true;
  void searchProviders(term, 8)
    .then((response) => {
      providerGroups.value = response.providers ?? [];
    })
    .catch(() => {
      providerGroups.value = [];
    })
    .finally(() => {
      providerLoading.value = false;
    });
}

function providerResultKey(group: ProviderSearchGroup, providerKey: string) {
  return `${group.external_library_id}:${providerKey}`;
}

async function onProviderAdd(group: ProviderSearchGroup, providerKey: string) {
  const key = providerResultKey(group, providerKey);
  const result = group.results.find((r) => r.provider_key === providerKey);
  if (!result || providerAdded.value[key]) return;
  delete providerImportError.value[key];
  try {
    const response = await importExternalEntity(group.external_library_id, {
      kind: result.kind as "track" | "album" | "artist" | "playlist",
      provider_key: providerKey,
    });
    providerAdded.value[key] = response.entity_id;
  } catch (err) {
    providerImportError.value[key] =
      getApiErrorMessage(err) || t("search.providerAddFailed");
  }
}

async function onRemoteLookup(term: string = query.value.trim()) {
  if (!term || remoteLookupBusy.value) return;
  remoteLookupBusy.value = true;
  remoteLookupError.value = null;
  try {
    const result = await remoteLookup(term);
    void router.push(result.url);
  } catch (err) {
    remoteLookupError.value =
      getApiErrorMessage(err) || t("remote.lookupFailed");
  } finally {
    remoteLookupBusy.value = false;
  }
}

function parseEntitiesParam(value: unknown): SearchSectionEntity[] {
  if (!value) return [];
  const list: string = Array.isArray(value)
    ? String(value[0] ?? "")
    : String(value);
  const parsed = list
    .split(",")
    .map((item) => item.trim().toLowerCase())
    .filter((item): item is SearchSectionEntity =>
      (SEARCH_ENTITIES as readonly string[]).includes(item),
    );
  return parsed.length ? parsed : [];
}

function sortOptions(entity: SearchSectionEntity) {
  const config = entityConfig(entity);
  return config.sortable.map((field) => ({
    value: field,
    label: t(`sort.fields.${field}`),
  }));
}

function syncRoute() {
  const trimmed = query.value.trim();
  const queryRecord: Record<string, string | undefined> = {};
  if (trimmed) {
    queryRecord.q = trimmed;
  }
  if (activeEntities.value.length < SEARCH_ENTITIES.length) {
    queryRecord.entities = activeEntities.value.join(",");
  }
  void router.replace({ name: "search", query: queryRecord });
}

async function performSearch() {
  hasSearched.value = true;
  syncRoute();
  remoteSection.value = null;
  remoteLookupError.value = null;
  providerGroups.value = [];
  providerAdded.value = {};
  providerImportError.value = {};
  const term = query.value.trim();
  directSections.value = [];
  if (isUrlQuery.value) {
    for (const entity of SEARCH_ENTITIES) {
      resetSection(entity);
    }
    runProviderSearch(term);
    directBusy.value = true;
    try {
      const response = await searchPreview(term);
      remoteAvailable.value = response.remote_available ?? false;
      directSections.value = response.sections;
    } catch {
      directSections.value = [];
    } finally {
      directBusy.value = false;
    }
    return;
  }
  const hashtag = term.startsWith("#");
  if (term && !hashtag) {
    runProviderSearch(term);
  } else {
    providerLoading.value = false;
  }
  await Promise.all([
    searchAll(query.value, activeEntities.value),
    term && !term.startsWith("#")
      ? searchPreview(term, ["remote"], 8)
          .then((response) => {
            remoteAvailable.value = response.remote_available ?? false;
            remoteSection.value =
              response.sections.find(
                (s) => (s.entity as string) === "remote",
              ) ?? null;
          })
          .catch(() => {
            remoteSection.value = null;
          })
      : Promise.resolve(),
  ]);
}

function onSearch() {
  performSearch();
}

function toggleEntity(entity: SearchSectionEntity) {
  const index = activeEntities.value.indexOf(entity);
  if (index >= 0) {
    if (activeEntities.value.length === 1) {
      return;
    }
    activeEntities.value.splice(index, 1);
    sections[entity].items = [];
    sections[entity].total = 0;
    sections[entity].offset = 0;
    sections[entity].page = 0;
  } else {
    activeEntities.value.push(entity);
    if (query.value.trim()) {
      void searchSection(entity);
    }
  }
  syncRoute();
}

async function fetchPreview(
  term: string,
  entities: SearchEntity[],
  limit: number,
) {
  const response = await searchPreview(term, entities, limit);
  remoteAvailable.value = response.remote_available ?? false;
  return response.sections;
}

function onSelectSuggestion(item: SearchResultItem) {
  if (item.url && item.url.startsWith("/")) {
    void router.push(item.url);
  }
}

function onPageChange(entity: SearchSectionEntity, page: number) {
  setPage(entity, page - 1);
  syncRoute();
}

function onSortChange(
  entity: SearchSectionEntity,
  field: string,
  direction: "asc" | "desc",
) {
  setSort(entity, field, direction);
  syncRoute();
}

onMounted(() => {
  const parsed = parseEntitiesParam(route.query.entities);
  activeEntities.value = parsed.length ? parsed : [...SEARCH_ENTITIES];
  query.value = String(route.query.q ?? "");
});

watch(query, () => performSearch());

const showStart = computed(() => !hasSearched.value || !query.value.trim());
// ``#term`` is a hashtag lookup: only the tags section is searched/rendered.
// URL queries bypass the per-entity sections entirely — the direct result
// block below renders the referenced entity on its own.
const visibleEntities = computed<SearchSectionEntity[]>(() =>
  isUrlQuery.value
    ? []
    : query.value.trim().startsWith("#")
      ? ["tags"]
      : activeEntities.value,
);
</script>

<template>
  <main class="search-view">
    <h1 class="search-view__title">{{ t("search.title") }}</h1>

    <SearchBar
      v-model="query"
      class="search-view__bar"
      :placeholder="t('search.placeholder')"
      :autocomplete="true"
      :autocomplete-entities="activeEntities"
      :autocomplete-fetcher="fetchPreview"
      :remote="remoteAvailable"
      @search="onSearch"
      @select-suggestion="onSelectSuggestion"
      @remote-lookup="onRemoteLookup"
    />

    <div
      class="search-view__filters"
      role="group"
      :aria-label="t('search.filters')"
    >
      <label
        v-for="entity in SEARCH_ENTITIES"
        :key="entity"
        class="search-view__filter"
      >
        <input
          type="checkbox"
          :checked="activeEntities.includes(entity)"
          :disabled="
            activeEntities.length === 1 && activeEntities[0] === entity
          "
          @change="toggleEntity(entity)"
        />
        {{ t(`search.entities.${entity}`) }}
      </label>
    </div>

    <p v-if="showStart" class="search-view__start">
      {{ t("search.start") }}
    </p>

    <div v-else class="search-view__sections">
      <template v-if="isUrlQuery">
        <section
          v-for="section in populatedDirectSections"
          :key="section.entity"
          class="search-view__section"
        >
          <header class="search-view__section-header">
            <h2 class="search-view__section-title">
              {{ t(`search.entities.${section.entity}`) }}
              <span class="search-view__section-count">
                ({{ section.total }})
              </span>
            </h2>
          </header>

          <ul class="search-view__grid search-view__grid--users">
            <li
              v-for="item in section.items"
              :key="item.id ?? item.url"
              class="search-view__item search-view__item--remote"
            >
              <img
                v-if="item.image_url"
                :src="item.image_url"
                :alt="item.title"
                class="search-view__thumb"
              />
              <span
                v-else
                class="search-view__thumb search-view__thumb--empty"
              />
              <RouterLink :to="item.url" class="search-view__link">
                {{ item.title }}
              </RouterLink>
              <span v-if="item.subtitle" class="search-view__meta">
                {{ item.subtitle }}
              </span>
            </li>
          </ul>
        </section>

        <div
          v-if="directBusy"
          class="search-view__section search-view__section-loading"
        >
          {{ t("common.loading") }}
        </div>
        <p
          v-else-if="
            !directItems.length && !providerHasResults && !providerLoading
          "
          class="search-view__section-empty"
        >
          {{ t("search.noResults") }}
        </p>
      </template>

      <section
        v-for="entity in visibleEntities"
        :key="entity"
        class="search-view__section"
      >
        <header class="search-view__section-header">
          <h2 class="search-view__section-title">
            {{ t(`search.entities.${entity}`) }}
            <span class="search-view__section-count">
              ({{ sections[entity].total }})
            </span>
          </h2>
          <SortControl
            :model-value="sections[entity].sortBy"
            :direction="sections[entity].sortDir"
            :options="sortOptions(entity)"
            @update:model-value="
              onSortChange(entity, $event, sections[entity].sortDir)
            "
            @update:direction="
              onSortChange(entity, sections[entity].sortBy, $event)
            "
          />
        </header>

        <div
          v-if="sections[entity].error"
          class="search-view__section-error"
          role="alert"
        >
          {{ sections[entity].error }}
          <AppButton size="sm" @click="retry(entity)">
            {{ t("common.retry") }}
          </AppButton>
        </div>

        <div
          v-else-if="sections[entity].loading && !sections[entity].items.length"
          class="search-view__section-loading"
        >
          {{ t("common.loading") }}
        </div>

        <p
          v-else-if="!sections[entity].items.length"
          class="search-view__section-empty"
        >
          {{ t("search.noResults") }}
        </p>

        <template v-else>
          <ul
            v-if="entity === 'tracks'"
            class="search-view__grid search-view__grid--tracks"
          >
            <li
              v-for="track in sections[entity].items"
              :key="track.id"
              class="search-view__item search-view__item--track"
            >
              <img
                v-if="track.image_url"
                :src="track.image_url"
                :alt="track.title"
                class="search-view__thumb"
              />
              <span
                v-else
                class="search-view__thumb search-view__thumb--empty"
              />
              <RouterLink :to="`/tracks/${track.id}`" class="search-view__link">
                {{ track.title }}
              </RouterLink>
              <span
                v-if="track.artist || track.album"
                class="search-view__meta"
              >
                <RouterLink
                  v-if="track.artist?.name?.length"
                  :to="`/artists/${track.artist.id}`"
                  class="search-view__meta-link"
                >
                  {{ track.artist.name }}
                </RouterLink>
                <span
                  v-if="
                    track.artist?.name?.length && track.album?.title?.length
                  "
                  class="search-view__meta-separator"
                >
                  &nbsp;·&nbsp;
                </span>
                <RouterLink
                  v-if="track.album?.title?.length"
                  :to="`/albums/${track.album.id}`"
                  class="search-view__meta-link"
                >
                  {{ track.album.title }}
                </RouterLink>
              </span>
            </li>
          </ul>

          <ul
            v-else-if="entity === 'albums'"
            class="search-view__grid search-view__grid--cards"
          >
            <li
              v-for="album in sections[entity].items"
              :key="album.id"
              class="search-view__card"
            >
              <AlbumCard :album="album" />
            </li>
          </ul>

          <ul
            v-else-if="entity === 'artists'"
            class="search-view__grid search-view__grid--cards"
          >
            <li
              v-for="artist in sections[entity].items"
              :key="artist.id"
              class="search-view__card"
            >
              <ArtistCard :artist="artist" />
            </li>
          </ul>

          <ul
            v-else-if="entity === 'playlists'"
            class="search-view__grid search-view__grid--cards"
          >
            <li
              v-for="playlist in sections[entity].items"
              :key="playlist.id"
              class="search-view__card"
            >
              <PlaylistCard :playlist="playlist" />
            </li>
          </ul>

          <ul
            v-else-if="entity === 'libraries'"
            class="search-view__grid search-view__grid--cards"
          >
            <li
              v-for="library in sections[entity].items"
              :key="library.id"
              class="search-view__card"
            >
              <LibraryCard :library="library" />
            </li>
          </ul>

          <ul
            v-else-if="entity === 'users'"
            class="search-view__grid search-view__grid--users"
          >
            <li
              v-for="user in sections[entity].items"
              :key="user.username"
              class="search-view__item search-view__item--user"
            >
              <UserLink
                :username="user.username"
                :display-name="user.display_name"
                :avatar-url="user.avatar_url"
                size="md"
              />
              <span
                v-if="user.bio"
                class="search-view__meta search-view__meta--bio"
              >
                {{ user.bio }}
              </span>
            </li>
          </ul>

          <ul
            v-else-if="entity === 'tags' || entity === 'genres'"
            class="search-view__grid search-view__grid--tags"
          >
            <li
              v-for="item in sections[entity].items"
              :key="item.name"
              class="search-view__tag"
            >
              <RouterLink
                :to="`/${entity}/${item.name}`"
                class="search-view__tag-link"
              >
                {{ item.name }}
              </RouterLink>
              <span class="search-view__tag-count">
                {{ t(`${entity}.itemCount`, { count: item.item_count }) }}
              </span>
            </li>
          </ul>
        </template>

        <AppPagination
          v-if="sections[entity].total > sections[entity].limit"
          class="search-view__pagination"
          :page="sections[entity].page + 1"
          :total="sections[entity].total"
          :per-page="sections[entity].limit"
          @update:page="onPageChange(entity, $event)"
        />
      </section>

      <section
        v-if="
          remoteAvailable &&
          (remoteSection?.items.length || remoteLookupBusy || remoteLookupError)
        "
        class="search-view__section"
      >
        <header class="search-view__section-header">
          <h2 class="search-view__section-title">
            {{ t("search.entities.remote") }}
            <span v-if="remoteSection" class="search-view__section-count">
              ({{ remoteSection.total }})
            </span>
          </h2>
        </header>

        <ul
          v-if="remoteSection?.items.length"
          class="search-view__grid search-view__grid--users"
        >
          <li
            v-for="item in remoteSection.items"
            :key="item.id ?? item.url"
            class="search-view__item search-view__item--remote"
          >
            <img
              v-if="item.image_url"
              :src="item.image_url"
              :alt="item.title"
              class="search-view__thumb"
            />
            <span v-else class="search-view__thumb search-view__thumb--empty" />
            <RouterLink :to="item.url" class="search-view__link">
              {{ item.title }}
            </RouterLink>
            <span v-if="item.subtitle" class="search-view__meta">
              {{ item.subtitle }}
            </span>
          </li>
        </ul>

        <div
          v-if="remoteLookupBusy || remoteLookupError"
          class="search-view__remote-status"
        >
          <span v-if="remoteLookupBusy" class="search-view__remote-busy">
            {{ t("remote.lookupBusy") }}
          </span>
          <span v-else class="search-view__remote-error" role="alert">
            {{ remoteLookupError }}
          </span>
        </div>
      </section>

      <section
        v-for="group in displayedProviderGroups"
        :key="group.external_library_id"
        class="search-view__section search-view__section--provider"
      >
        <header class="search-view__section-header">
          <h2 class="search-view__section-title">
            {{
              t("search.providerGroup", {
                provider: group.provider_type,
                name: group.library_name || "",
              })
            }}
            <span
              v-if="!group.owned && group.owner_username"
              class="search-view__section-owner"
            >
              {{ t("search.providerShared", { owner: group.owner_username }) }}
            </span>
            <span class="search-view__section-count">
              ({{ group.results.length }})
            </span>
          </h2>
        </header>

        <div v-if="group.error" class="search-view__section-error" role="alert">
          {{ group.error }}
        </div>

        <p v-else-if="!group.results.length" class="search-view__section-empty">
          {{ t("search.noResults") }}
        </p>

        <ul v-else class="search-view__grid search-view__grid--tracks">
          <li
            v-for="item in group.results"
            :key="item.provider_key"
            class="search-view__item search-view__item--provider"
          >
            <img
              v-if="item.image_url"
              :src="item.image_url"
              :alt="item.title"
              class="search-view__thumb"
            />
            <span v-else class="search-view__thumb search-view__thumb--empty" />
            <span class="search-view__provider-body">
              <span class="search-view__provider-kind">
                {{ t(`search.entities.${item.kind}s`, item.kind) }}
              </span>
              <a
                v-if="item.external_url"
                :href="item.external_url"
                target="_blank"
                rel="noopener noreferrer"
                class="search-view__link"
              >
                {{ item.title }}
              </a>
              <span v-else class="search-view__link">{{ item.title }}</span>
              <span v-if="item.subtitle" class="search-view__meta">
                {{ item.subtitle }}
              </span>
              <span
                v-if="
                  providerImportError[
                    providerResultKey(group, item.provider_key)
                  ]
                "
                class="search-view__provider-error"
                role="alert"
              >
                {{
                  providerImportError[
                    providerResultKey(group, item.provider_key)
                  ]
                }}
              </span>
            </span>
            <AppButton
              v-if="group.owned"
              size="sm"
              :disabled="
                !!providerAdded[providerResultKey(group, item.provider_key)]
              "
              @click="onProviderAdd(group, item.provider_key)"
            >
              {{
                providerAdded[providerResultKey(group, item.provider_key)]
                  ? t("search.providerAdded")
                  : t("search.providerAdd")
              }}
            </AppButton>
          </li>
        </ul>
      </section>

      <section
        v-if="providerLoading"
        class="search-view__section search-view__section--provider"
      >
        <header class="search-view__section-header">
          <h2 class="search-view__section-title">
            {{ t("search.providerResults") }}
          </h2>
        </header>
        <div class="search-view__section-loading">
          {{ t("common.loading") }}
        </div>
      </section>
    </div>
  </main>
</template>

<style scoped>
.search-view {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.search-view__title {
  margin: 0;
  font-size: 1.75rem;
}

.search-view__bar {
  width: 100%;
  max-width: 48rem;
}

.search-view__filters {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
}

.search-view__filter {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
}

.search-view__start,
.search-view__section-empty {
  color: var(--color-text-muted);
}

.search-view__sections {
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
}

.search-view__section {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.search-view__section-header {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
}

.search-view__section-title {
  margin: 0;
  font-size: 1.25rem;
}

.search-view__section-count {
  font-weight: normal;
  color: var(--color-text-muted);
}

.search-view__section-owner {
  font-weight: normal;
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}

.search-view__section-error {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  color: var(--color-danger);
}

.search-view__section-loading {
  color: var(--color-text-muted);
}

.search-view__grid {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: var(--space-4);
}

.search-view__grid--cards {
  grid-template-columns: repeat(auto-fill, minmax(14rem, 1fr));
}

.search-view__grid--tracks,
.search-view__grid--users,
.search-view__grid--tags {
  grid-template-columns: repeat(auto-fill, minmax(20rem, 1fr));
}

.search-view__item--track,
.search-view__item--user,
.search-view__item--remote,
.search-view__tag {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background-color: var(--color-surface);
}

.search-view__item--track {
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-2);
}

.search-view__thumb {
  width: 2.5rem;
  height: 2.5rem;
  border-radius: var(--radius-sm);
  object-fit: cover;
  background-color: var(--color-surface-raised);
}

.search-view__thumb--empty {
  display: inline-block;
}

.search-view__link,
.search-view__tag-link,
.search-view__meta-link {
  color: var(--color-text);
  text-decoration: none;
  font-weight: 500;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.search-view__link:hover,
.search-view__tag-link:hover,
.search-view__meta-link:hover {
  text-decoration: underline;
}

.search-view__meta-link {
  color: var(--color-text-muted);
  font-weight: normal;
}

.search-view__meta {
  color: var(--color-text-muted);
  font-size: var(--font-size-sm);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.search-view__meta--bio {
  flex: 1 1 auto;
}

.search-view__item--provider {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background-color: var(--color-surface);
}

.search-view__provider-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  flex: 1 1 auto;
  min-width: 0;
}

.search-view__provider-kind {
  color: var(--color-text-muted);
  font-size: var(--font-size-xs);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.search-view__provider-error {
  color: var(--color-danger);
  font-size: var(--font-size-sm);
}

.search-view__tag-count {
  color: var(--color-text-muted);
  font-size: var(--font-size-sm);
}

.search-view__remote-busy {
  color: var(--color-text-muted);
  font-size: var(--font-size-sm);
}

.search-view__remote-error {
  color: var(--color-danger);
  font-size: var(--font-size-sm);
}
</style>
