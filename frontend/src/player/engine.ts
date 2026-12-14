import { streamUrl } from "@/api/stream";
import { markEpisodePlayed } from "@/api/podcasts";
import { addRemoteListen, reportRemoteNowPlaying } from "@/api/remote";
import { getScrobbleStatus, reportNowPlaying } from "@/api/scrobbling";
import type { QueueTrack, EngineCallbacks } from "./types";
import {
  HistoryReporter,
  HISTORY_DEFAULT_MIN_SECONDS,
  HISTORY_DEFAULT_MIN_PERCENT,
} from "./historyReporter";

export class PlayerEngine {
  private primary: HTMLAudioElement;
  private preload: HTMLAudioElement;
  private callbacks: EngineCallbacks = {};
  private nextTrack: QueueTrack | null = null;
  private currentUrl = "";
  private history: HistoryReporter;
  private pendingStartAt: number | undefined;
  private pendingNowPlaying: { id: string; remote: boolean } | null = null;
  private scrobbleActive = false;
  // True between a src (re)assignment and the element becoming playable
  // again. The media load algorithm pauses the element when src changes
  // and fires a ``pause`` event once the pending ``play()`` has already
  // re-taken it; that artifact must not reach the UI, because
  // ``mediaSession.playbackState = "paused"`` tells Android Chrome
  // playback stopped and a hidden (screen-locked) page then gets frozen
  // during the load gap — killing the track that was about to start.
  private suppressPauseUntilReady = false;

  private boundTimeUpdate: (event: Event) => void;
  private boundLoadedMetadata: (event: Event) => void;
  private boundPlay: (event: Event) => void;
  private boundPause: (event: Event) => void;
  private boundWaiting: (event: Event) => void;
  private boundStalled: (event: Event) => void;
  private boundEnded: (event: Event) => void;
  private boundError: (event: Event) => void;
  private boundCanPlay: (event: Event) => void;

  constructor() {
    this.primary = new Audio();
    this.preload = new Audio();
    this.history = new HistoryReporter();

    // Both elements carry listeners for their whole lifetime; handlers
    // ignore events from the element that is not currently active. Track
    // changes hand the "primary" role over instead of reassigning src on
    // the playing element: reassigning src destroys the element's media
    // player, which orphans the Android media session — with the screen
    // locked, Chrome then freezes the page during the reload gap and
    // playback dies a second or two into the new track.
    this.boundTimeUpdate = (event) =>
      this.forActive(event, () => this.handleTimeUpdate());
    this.boundLoadedMetadata = (event) =>
      this.forActive(event, () => this.handleLoadedMetadata());
    this.boundPlay = (event) => this.forActive(event, () => this.handlePlay());
    this.boundPause = (event) =>
      this.forActive(event, () => this.handlePause());
    this.boundWaiting = (event) =>
      this.forActive(event, () => this.handleWaiting());
    this.boundStalled = (event) =>
      this.forActive(event, () => this.handleStalled());
    this.boundEnded = (event) =>
      this.forActive(event, () => this.handleEnded());
    this.boundError = (event) =>
      this.forActive(event, () => this.handleError());
    this.boundCanPlay = (event) =>
      this.forActive(event, () => this.handleCanPlay());
  }

  /** Run ``fn`` only when ``event`` comes from the active element. */
  private forActive(event: Event, fn: () => void) {
    if (event.currentTarget !== this.primary) return;
    fn();
  }

  init(callbacks: EngineCallbacks) {
    this.callbacks = callbacks;
    this.removeListeners(this.primary);
    this.removeListeners(this.preload);
    this.addListeners(this.primary);
    this.addListeners(this.preload);
    void this.refreshScrobbleStatus();
  }

  /**
   * Fetch the instance scrobble status and adopt the user's thresholds.
   *
   * Adopt the user's scrobble thresholds as the listen-report thresholds.
   * Without a scrobble config the API reports the server defaults
   * (``min_percent`` null), so the local 50% history default stays.
   *
   * Safe to re-run: called at boot, when auth flips to "authenticated", and
   * after scrobble settings change — a session that boots logged out (or
   * that connects a Last.fm account mid-session) still gets now-playing
   * reports without a reload.
   */
  async refreshScrobbleStatus(): Promise<void> {
    try {
      const status = await getScrobbleStatus();
      // ``min_percent`` is only set for users with an active scrobble
      // config, so it doubles as the "submit now-playing" signal.
      this.scrobbleActive = status.thresholds.min_percent != null;
      this.history.setThresholds(
        status.thresholds.min_seconds,
        status.thresholds.min_percent ?? HISTORY_DEFAULT_MIN_PERCENT,
      );
    } catch {
      // Unauthenticated or unreachable — keep now-playing off until the
      // next successful refresh.
      this.scrobbleActive = false;
    }
  }

  /** Disable now-playing reports and restore default listen thresholds. */
  resetScrobbleStatus(): void {
    this.scrobbleActive = false;
    this.history.setThresholds(
      HISTORY_DEFAULT_MIN_SECONDS,
      HISTORY_DEFAULT_MIN_PERCENT,
    );
  }

  load(track: QueueTrack, startAt?: number) {
    this.pendingStartAt = startAt;
    // Podcast episodes report to the played-state endpoint so the unplayed
    // counters on /podcasts stay accurate. Cached remote objects report
    // against their ``remote_objects`` row — the remote listen endpoint
    // records history and enqueues the scrobble. Bare remote attachment
    // audio has no cached row, so there is nothing to report against.
    if (track.podcast_episode_id) {
      this.history.load(track.podcast_episode_id, markEpisodePlayed);
    } else if (track.remote) {
      this.history.load(track.remote_object_id ?? null, addRemoteListen);
    } else {
      this.history.load(track.id);
    }
    // Stream requests can't signal a real play (preload fetches upcoming
    // tracks too), so now-playing is reported on the first play event.
    this.pendingNowPlaying = track.podcast_episode_id
      ? null
      : track.remote
        ? track.remote_object_id
          ? { id: track.remote_object_id, remote: true }
          : null
        : { id: track.id, remote: false };
    this.callbacks.onStateChange?.("loading");

    const url = streamUrl(track);
    if (this.currentUrl === url && srcOf(this.primary) === url) {
      // Same track already loaded (e.g. after gapless swap). Just reset
      // position and play state, without re-requesting the resource.
      this.primary.currentTime = startAt ?? 0;
      return;
    }

    if (srcOf(this.preload) === url) {
      // The next track is already buffered on the preload element: hand
      // the primary role over instead of reassigning src (see the
      // constructor note on media session orphaning).
      this.swapElements();
      this.currentUrl = url;
      this.primary.currentTime = startAt ?? 0;
      return;
    }

    this.currentUrl = url;
    this.suppressPauseUntilReady = true;
    this.primary.src = url;
    this.primary.load();
  }

  play() {
    const promise = this.primary.play();
    if (promise && typeof promise.catch === "function") {
      promise.catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (
          err &&
          typeof err === "object" &&
          "name" in err &&
          err.name === "AbortError"
        )
          return;
        console.warn("play() failed", err);
      });
    }
  }

  pause() {
    this.primary.pause();
  }

  seek(seconds: number) {
    this.primary.currentTime = seconds;
  }

  setVolume(volume: number, muted: boolean) {
    // Both elements: the preload element becomes primary on a swap and
    // must not flash in with a stale volume/mute state.
    for (const audio of [this.primary, this.preload]) {
      audio.volume = volume;
      audio.muted = muted;
    }
  }

  setNextTrack(track: QueueTrack | null) {
    this.nextTrack = track;
    if (!track) {
      this.preload.src = "";
    }
  }

  destroy() {
    for (const audio of [this.primary, this.preload]) {
      this.removeListeners(audio);
      audio.pause();
      audio.src = "";
    }
    this.currentUrl = "";
    this.nextTrack = null;
  }

  private addListeners(audio: HTMLAudioElement) {
    audio.addEventListener("timeupdate", this.boundTimeUpdate);
    audio.addEventListener("loadedmetadata", this.boundLoadedMetadata);
    audio.addEventListener("play", this.boundPlay);
    audio.addEventListener("pause", this.boundPause);
    audio.addEventListener("waiting", this.boundWaiting);
    audio.addEventListener("stalled", this.boundStalled);
    audio.addEventListener("ended", this.boundEnded);
    audio.addEventListener("error", this.boundError);
    audio.addEventListener("canplay", this.boundCanPlay);
  }

  private removeListeners(audio: HTMLAudioElement) {
    audio.removeEventListener("timeupdate", this.boundTimeUpdate);
    audio.removeEventListener("loadedmetadata", this.boundLoadedMetadata);
    audio.removeEventListener("play", this.boundPlay);
    audio.removeEventListener("pause", this.boundPause);
    audio.removeEventListener("waiting", this.boundWaiting);
    audio.removeEventListener("stalled", this.boundStalled);
    audio.removeEventListener("ended", this.boundEnded);
    audio.removeEventListener("error", this.boundError);
    audio.removeEventListener("canplay", this.boundCanPlay);
  }

  private handleCanPlay() {
    this.suppressPauseUntilReady = false;
    if (this.pendingStartAt !== undefined) {
      this.primary.currentTime = this.pendingStartAt;
      this.pendingStartAt = undefined;
    }
  }

  private handleTimeUpdate() {
    const t = this.primary.currentTime;
    const d = this.primary.duration;
    this.callbacks.onTimeUpdate?.(t);
    this.history.onTimeUpdate(t, d);

    if (this.nextTrack && d > 0) {
      const progress = t / d;
      if (progress >= 0.8) {
        const url = streamUrl(this.nextTrack);
        if (srcOf(this.preload) !== url) {
          this.preload.src = url;
          this.preload.load();
        }
      }
    }
  }

  private handleLoadedMetadata() {
    const d = this.primary.duration;
    this.callbacks.onDuration?.(d);
    this.history.setDuration(d);
  }

  private handlePlay() {
    this.suppressPauseUntilReady = false;
    if (this.pendingNowPlaying && this.scrobbleActive) {
      const pending = this.pendingNowPlaying;
      const report = pending.remote ? reportRemoteNowPlaying : reportNowPlaying;
      report(pending.id).catch((err: unknown) => {
        console.warn("Failed to report now playing", err);
      });
    }
    this.pendingNowPlaying = null;
    this.callbacks.onStateChange?.("playing");
  }

  private handlePause() {
    // The load algorithm fires ``pause`` after the pending ``play()`` has
    // already re-taken the element (``paused`` back to false): swallow
    // that artifact so the media session keeps reporting "playing" across
    // the track-change gap. A genuine pause (``paused === true``) — user,
    // headset or audio-focus loss — still propagates.
    if (this.suppressPauseUntilReady && !this.primary.paused) return;
    this.suppressPauseUntilReady = false;
    this.callbacks.onStateChange?.("paused");
  }

  private handleWaiting() {
    this.callbacks.onStateChange?.("loading");
  }

  private handleStalled() {
    this.callbacks.onStateChange?.("loading");
  }

  private handleEnded() {
    if (this.nextTrack && srcOf(this.preload)) {
      this.swapElements();
    }
    this.callbacks.onEnded?.();
  }

  /**
   * Hand the primary role to the preloaded element. The spent element
   * becomes the next preload target; its resource is released so two
   * tracks are never decoded at once.
   */
  private swapElements() {
    const spent = this.primary;
    const ready = this.preload;
    this.primary = ready;
    this.preload = spent;
    this.currentUrl = srcOf(ready);
    spent.pause();
    spent.src = "";
  }

  private handleError() {
    this.suppressPauseUntilReady = false;
    this.callbacks.onError?.(this.primary.error);
    this.callbacks.onStateChange?.("error");
  }
}

/**
 * The ``src`` IDL attribute returns the base-URL-resolved absolute URL in
 * browsers while every comparison here uses the relative ``streamUrl``
 * value the source was assigned with. Read the content attribute (which
 * keeps the assigned value); fall back to the IDL value for environments
 * that stub ``src`` as a plain property without reflecting the attribute
 * (the jsdom test setup).
 */
function srcOf(audio: HTMLAudioElement): string {
  const raw = audio.getAttribute("src");
  return raw ?? audio.src ?? "";
}

export const playerEngine = new PlayerEngine();
