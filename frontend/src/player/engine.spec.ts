import { describe, it, expect, beforeEach, vi } from "vitest";
import { PlayerEngine } from "./engine";
import type { QueueTrack } from "./types";
import * as historyApi from "@/api/history";
import * as podcastsApi from "@/api/podcasts";
import * as remoteApi from "@/api/remote";
import * as scrobblingApi from "@/api/scrobbling";

vi.mock("@/api/stream", () => ({
  streamUrl: (track: { id: string }) => `/stream/${track.id}`,
}));

vi.mock("@/api/history", () => ({
  addHistory: vi.fn(() => Promise.resolve()),
}));

vi.mock("@/api/podcasts", () => ({
  markEpisodePlayed: vi.fn(() => Promise.resolve()),
}));

vi.mock("@/api/remote", () => ({
  addRemoteListen: vi.fn(() => Promise.resolve()),
  reportRemoteNowPlaying: vi.fn(() => Promise.resolve()),
}));

vi.mock("@/api/scrobbling", () => ({
  getScrobbleStatus: vi.fn(() =>
    Promise.resolve({
      enabled: true,
      services: [],
      thresholds: { min_seconds: 30, min_percent: null },
      config: null,
    }),
  ),
  reportNowPlaying: vi.fn(() => Promise.resolve()),
}));

function makeTrack(id: string): QueueTrack {
  return {
    id,
    title: `Track ${id}`,
    artist_id: `artist-${id}`,
    artist_name: `Artist ${id}`,
    visibility: "public",
  };
}

describe("PlayerEngine", () => {
  let engine: PlayerEngine;
  let primary: HTMLAudioElement;
  let preload: HTMLAudioElement;

  beforeEach(() => {
    vi.mocked(historyApi.addHistory).mockClear();
    vi.mocked(podcastsApi.markEpisodePlayed).mockClear();
    vi.mocked(remoteApi.addRemoteListen).mockClear();
    vi.mocked(remoteApi.reportRemoteNowPlaying).mockClear();
    vi.mocked(scrobblingApi.reportNowPlaying).mockClear();
    engine = new PlayerEngine();
    primary = (engine as unknown as { primary: HTMLAudioElement }).primary;
    preload = (engine as unknown as { preload: HTMLAudioElement }).preload;
    for (const audio of [primary, preload]) {
      audio.currentTime = 0;
      (audio as unknown as { duration: number }).duration = 0;
      (audio as unknown as { paused: boolean }).paused = true;
      audio.src = "";
      audio.volume = 1;
      audio.muted = false;
      audio.play = vi.fn(() => Promise.resolve());
      audio.pause = vi.fn();
      audio.load = vi.fn();
    }
  });

  it("load sets the primary source and starts loading", () => {
    const onStateChange = vi.fn();
    engine.init({ onStateChange });
    const track = makeTrack("a");

    engine.load(track);

    expect(primary.src).toBe("/stream/a");
    expect(primary.load).toHaveBeenCalled();
    expect(onStateChange).toHaveBeenCalledWith("loading");
  });

  it("load + play fires loading then playing", () => {
    const onStateChange = vi.fn();
    engine.init({ onStateChange });
    const track = makeTrack("a");

    engine.load(track);
    engine.play();

    expect(primary.play).toHaveBeenCalled();
    expect(onStateChange).toHaveBeenCalledWith("loading");
  });

  it("play event triggers playing state", () => {
    const onStateChange = vi.fn();
    engine.init({ onStateChange });
    primary.dispatchEvent(new Event("play"));
    expect(onStateChange).toHaveBeenCalledWith("playing");
  });

  it("pause event triggers paused state", () => {
    const onStateChange = vi.fn();
    engine.init({ onStateChange });
    primary.dispatchEvent(new Event("pause"));
    expect(onStateChange).toHaveBeenCalledWith("paused");
  });

  it("seek updates currentTime", () => {
    engine.init({});
    engine.seek(30);
    expect(primary.currentTime).toBe(30);
  });

  it("setVolume updates volume and muted", () => {
    engine.init({});
    engine.setVolume(0.5, true);
    expect(primary.volume).toBe(0.5);
    expect(primary.muted).toBe(true);
  });

  it("timeupdate reports time and preloads the next track at 80%", () => {
    const onTimeUpdate = vi.fn();
    engine.init({ onTimeUpdate });
    const current = makeTrack("a");
    const next = makeTrack("b");

    engine.load(current);
    engine.setNextTrack(next);
    (primary as unknown as { duration: number }).duration = 100;
    primary.currentTime = 82;
    primary.dispatchEvent(new Event("timeupdate"));

    expect(onTimeUpdate).toHaveBeenCalledWith(82);
    const preload = (engine as unknown as { preload: HTMLAudioElement })
      .preload;
    expect(preload.src).toBe("/stream/b");
    expect(preload.load).toHaveBeenCalled();
  });

  it("ended hands the primary role to the preloaded element", () => {
    const onEnded = vi.fn();
    engine.init({ onEnded });
    const current = makeTrack("a");
    const next = makeTrack("b");

    engine.load(current);
    engine.setNextTrack(next);
    preload.src = "/stream/b";

    primary.dispatchEvent(new Event("ended"));

    // Role swap: the preloaded element is now primary with its source
    // untouched — reassigning src on the playing element would destroy
    // its media player and orphan the Android media session.
    expect((engine as unknown as { primary: HTMLAudioElement }).primary).toBe(
      preload,
    );
    expect(preload.src).toBe("/stream/b");
    expect(primary.src).toBe("");
    expect(primary.play).not.toHaveBeenCalled();
    expect(preload.play).not.toHaveBeenCalled();
    expect(onEnded).toHaveBeenCalled();
  });

  it("loading the preloaded next track swaps elements instead of reassigning src", () => {
    const onStateChange = vi.fn();
    engine.init({ onStateChange });
    const current = makeTrack("a");
    const next = makeTrack("b");

    engine.load(current);
    engine.setNextTrack(next);
    preload.src = "/stream/b";
    const primaryLoadCalls = (primary.load as ReturnType<typeof vi.fn>).mock
      .calls.length;

    engine.load(next);
    engine.play();

    expect((engine as unknown as { primary: HTMLAudioElement }).primary).toBe(
      preload,
    );
    expect(preload.src).toBe("/stream/b");
    expect(preload.play).toHaveBeenCalled();
    // The spent element is released, not re-pointed at the new track.
    expect(primary.src).toBe("");
    expect(primary.load).toHaveBeenCalledTimes(primaryLoadCalls);
  });

  it("swallows the load-algorithm pause artifact so the session stays playing", () => {
    const onStateChange = vi.fn();
    engine.init({ onStateChange });

    engine.load(makeTrack("a"));
    engine.play();
    // The pending play() has re-taken the element by the time the queued
    // pause event from the load algorithm fires.
    (primary as unknown as { paused: boolean }).paused = false;
    primary.dispatchEvent(new Event("pause"));

    expect(onStateChange).not.toHaveBeenCalledWith("paused");
  });

  it("still reports a genuine pause that lands during the load gap", () => {
    const onStateChange = vi.fn();
    engine.init({ onStateChange });

    engine.load(makeTrack("a"));
    engine.play();
    (primary as unknown as { paused: boolean }).paused = true;
    primary.dispatchEvent(new Event("pause"));

    expect(onStateChange).toHaveBeenCalledWith("paused");
  });

  it("setVolume applies to both elements", () => {
    engine.init({});

    engine.setVolume(0.5, true);

    expect(primary.volume).toBe(0.5);
    expect(primary.muted).toBe(true);
    expect(preload.volume).toBe(0.5);
    expect(preload.muted).toBe(true);
  });

  it("does not reload the preload element once the next track is buffered", () => {
    const onTimeUpdate = vi.fn();
    engine.init({ onTimeUpdate });
    engine.load(makeTrack("a"));
    engine.setNextTrack(makeTrack("b"));
    (primary as unknown as { duration: number }).duration = 100;
    primary.currentTime = 82;
    primary.dispatchEvent(new Event("timeupdate"));
    const loadCalls = (preload.load as ReturnType<typeof vi.fn>).mock.calls
      .length;

    primary.dispatchEvent(new Event("timeupdate"));

    expect(preload.load).toHaveBeenCalledTimes(loadCalls);
  });

  it("loadedmetadata reports duration", () => {
    const onDuration = vi.fn();
    engine.init({ onDuration });
    (primary as unknown as { duration: number }).duration = 123;
    primary.dispatchEvent(new Event("loadedmetadata"));
    expect(onDuration).toHaveBeenCalledWith(123);
  });

  it("error reports the error and sets error state", () => {
    const onError = vi.fn();
    const onStateChange = vi.fn();
    engine.init({ onError, onStateChange });
    (primary as unknown as { error: MediaError }).error = {
      code: 1,
    } as MediaError;
    primary.dispatchEvent(new Event("error"));
    expect(onError).toHaveBeenCalled();
    expect(onStateChange).toHaveBeenCalledWith("error");
  });

  it("waiting and stalled set loading state", () => {
    const onStateChange = vi.fn();
    engine.init({ onStateChange });
    primary.dispatchEvent(new Event("waiting"));
    expect(onStateChange).toHaveBeenCalledWith("loading");
    onStateChange.mockClear();
    primary.dispatchEvent(new Event("stalled"));
    expect(onStateChange).toHaveBeenCalledWith("loading");
  });

  it("canplay applies the requested start time", () => {
    engine.init({});
    const track = makeTrack("a");
    engine.load(track, 33);
    primary.dispatchEvent(new Event("canplay"));
    expect(primary.currentTime).toBe(33);
  });

  it("play logs non-AbortError rejections", async () => {
    const warnSpy = vi.spyOn(console, "warn").mockImplementation(() => {});
    (primary as unknown as { play: () => Promise<void> }).play = () =>
      Promise.reject(new Error("not allowed"));
    engine.init({});
    engine.play();
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(warnSpy).toHaveBeenCalledWith("play() failed", expect.any(Error));
    warnSpy.mockRestore();
  });

  it("setNextTrack with null clears the preload source", () => {
    engine.init({});
    const next = makeTrack("b");
    engine.setNextTrack(next);
    const preload = (engine as unknown as { preload: HTMLAudioElement })
      .preload;
    preload.src = "/stream/b";
    engine.setNextTrack(null);
    expect(preload.src).toBe("");
  });

  it("destroy clears state and removes listeners", () => {
    engine.init({});
    const track = makeTrack("a");
    engine.load(track);
    engine.destroy();
    expect(primary.src).toBe("");
    expect(primary.pause).toHaveBeenCalled();
  });

  it("reports podcast episodes via markEpisodePlayed at the threshold", () => {
    engine.init({});
    const track = {
      ...makeTrack("ep"),
      remote: true,
      stream_url: "https://example.com/ep.mp3",
      podcast_episode_id: "episode-1",
    };

    engine.load(track);
    (primary as unknown as { duration: number }).duration = 60;
    primary.currentTime = 31;
    primary.dispatchEvent(new Event("timeupdate"));

    expect(podcastsApi.markEpisodePlayed).toHaveBeenCalledWith("episode-1");
  });

  const activeScrobbleStatus = {
    enabled: true,
    services: [],
    thresholds: { min_seconds: 30, min_percent: 25 },
    config: {
      service: "lastfm",
      username: "a",
      enabled: true,
      min_seconds: 30,
      min_percent: 25,
      last_scrobbled_at: null,
      last_error: null,
    },
  };

  it("reports now playing on the first real play when scrobbling is active", async () => {
    vi.mocked(scrobblingApi.getScrobbleStatus).mockResolvedValueOnce(
      activeScrobbleStatus,
    );
    engine.init({});
    await Promise.resolve();
    engine.load(makeTrack("a"));

    primary.dispatchEvent(new Event("play"));
    expect(scrobblingApi.reportNowPlaying).toHaveBeenCalledWith("a");

    // Pause/resume must not re-report.
    primary.dispatchEvent(new Event("pause"));
    primary.dispatchEvent(new Event("play"));
    expect(scrobblingApi.reportNowPlaying).toHaveBeenCalledTimes(1);
  });

  it("does not report now playing without an active scrobble config", async () => {
    engine.init({});
    await Promise.resolve();
    engine.load(makeTrack("a"));
    primary.dispatchEvent(new Event("play"));
    expect(scrobblingApi.reportNowPlaying).not.toHaveBeenCalled();
  });

  it("reports now playing for cached remote tracks when scrobbling is active", async () => {
    vi.mocked(scrobblingApi.getScrobbleStatus).mockResolvedValueOnce(
      activeScrobbleStatus,
    );
    engine.init({});
    await Promise.resolve();

    engine.load({
      ...makeTrack("r"),
      remote: true,
      remote_object_id: "remote-obj-1",
      stream_url: "https://example.com/r.mp3",
    });
    primary.dispatchEvent(new Event("play"));
    expect(remoteApi.reportRemoteNowPlaying).toHaveBeenCalledWith(
      "remote-obj-1",
    );
    expect(scrobblingApi.reportNowPlaying).not.toHaveBeenCalled();
  });

  it("reports now playing after a mid-session status refresh", async () => {
    // Booted without a usable session: the init fetch fails and
    // scrobbleActive stays false.
    vi.mocked(scrobblingApi.getScrobbleStatus).mockRejectedValueOnce(
      new Error("unauthorized"),
    );
    engine.init({});
    await Promise.resolve();
    engine.load(makeTrack("a"));
    primary.dispatchEvent(new Event("play"));
    expect(scrobblingApi.reportNowPlaying).not.toHaveBeenCalled();

    // A later refresh (login, scrobble account connect) flips reporting on.
    vi.mocked(scrobblingApi.getScrobbleStatus).mockResolvedValueOnce(
      activeScrobbleStatus,
    );
    await engine.refreshScrobbleStatus();
    engine.load(makeTrack("b"));
    primary.dispatchEvent(new Event("play"));
    expect(scrobblingApi.reportNowPlaying).toHaveBeenCalledWith("b");
  });

  it("resetScrobbleStatus disables now-playing reports", async () => {
    vi.mocked(scrobblingApi.getScrobbleStatus).mockResolvedValueOnce(
      activeScrobbleStatus,
    );
    engine.init({});
    await Promise.resolve();
    engine.resetScrobbleStatus();
    engine.load(makeTrack("a"));
    primary.dispatchEvent(new Event("play"));
    expect(scrobblingApi.reportNowPlaying).not.toHaveBeenCalled();
  });

  it("does not report now playing for uncached remote or podcast tracks", async () => {
    vi.mocked(scrobblingApi.getScrobbleStatus).mockResolvedValueOnce(
      activeScrobbleStatus,
    );
    engine.init({});
    await Promise.resolve();

    // Bare remote attachment audio has no cached remote_objects row.
    engine.load({
      ...makeTrack("r"),
      remote: true,
      stream_url: "https://example.com/r.mp3",
    });
    primary.dispatchEvent(new Event("play"));
    expect(scrobblingApi.reportNowPlaying).not.toHaveBeenCalled();
    expect(remoteApi.reportRemoteNowPlaying).not.toHaveBeenCalled();

    engine.load({
      ...makeTrack("ep"),
      remote: true,
      stream_url: "https://example.com/ep.mp3",
      podcast_episode_id: "episode-1",
    });
    primary.dispatchEvent(new Event("play"));
    expect(scrobblingApi.reportNowPlaying).not.toHaveBeenCalled();
    expect(remoteApi.reportRemoteNowPlaying).not.toHaveBeenCalled();
  });

  it("reports cached remote listens via addRemoteListen at the threshold", () => {
    engine.init({});
    const track = {
      ...makeTrack("r"),
      remote: true,
      remote_object_id: "remote-obj-1",
      stream_url: "https://example.com/r.mp3",
    };

    engine.load(track);
    (primary as unknown as { duration: number }).duration = 60;
    primary.currentTime = 31;
    primary.dispatchEvent(new Event("timeupdate"));

    expect(remoteApi.addRemoteListen).toHaveBeenCalledWith("remote-obj-1");
    expect(historyApi.addHistory).not.toHaveBeenCalled();
    expect(podcastsApi.markEpisodePlayed).not.toHaveBeenCalled();
  });

  it("does not report generic remote tracks", () => {
    engine.init({});
    const track = {
      ...makeTrack("r"),
      remote: true,
      stream_url: "https://example.com/r.mp3",
    };

    engine.load(track);
    (primary as unknown as { duration: number }).duration = 60;
    primary.currentTime = 31;
    primary.dispatchEvent(new Event("timeupdate"));

    expect(historyApi.addHistory).not.toHaveBeenCalled();
    expect(remoteApi.addRemoteListen).not.toHaveBeenCalled();
    expect(podcastsApi.markEpisodePlayed).not.toHaveBeenCalled();
  });
});
