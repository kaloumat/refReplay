"""One replay clock across independent camera tracks."""


class Transport:
    def __init__(self):
        self.store = None
        self.tracks = []
        self.index = 0
        self.position = 0.
        self.live = True
        self.live_delay = 0.
        self.playing = False
        self.speed = 1.
        self._anchor_wall = self._anchor_media = 0.
        self.loop_clips = False
        self._clips = []
        self._clip_index = 0

    def attach(self, store, live=False, tracks=None, live_delay=0.):
        self._clips.clear()
        self.loop_clips = False
        self.store, self.index = store, 0
        self.tracks = list(tracks) if tracks is not None else [store]
        self.position = store.timestamp(0) if len(store) else 0.
        self.live, self.playing = live, False
        self.live_delay = live_delay

    def bounds(self):
        available = [s for s in self.tracks if len(s)]
        if not available:
            return None
        return min(s.timestamp(0) for s in available), max(s.timestamp(len(s)-1) for s in available)

    def _map_position(self):
        self.index = self.store.nearest_index(self.position) if self.store is not None and len(self.store) else 0

    def switch_store(self, store, now):
        self.tick(now)
        self.store = store
        self._map_position()

    def seek(self, index):
        if self.store is None or not len(self.store):
            return
        self._clips.clear()
        self.live = self.playing = False
        self.index = max(0, min(index, len(self.store)-1))
        self.position = self.store.timestamp(self.index)

    def seek_time(self, position):
        bounds = self.bounds()
        if bounds is None:
            return
        self._clips.clear()
        self.live = self.playing = False
        self.position = max(bounds[0], min(position, bounds[1]))
        self._map_position()

    def _follow_live(self, bounds):
        if self.live and bounds is not None:
            self.position = max(bounds[0], bounds[1] - self.live_delay)
            self._map_position()

    def step(self, delta):
        self._follow_live(self.bounds())
        self.seek(self.index + delta)

    def pause(self, now):
        self.tick(now)
        self.live = self.playing = False

    def play(self, now):
        bounds = self.bounds()
        if bounds is None:
            return
        self._follow_live(bounds)
        self.live, self.playing = False, True
        self._anchor_wall, self._anchor_media = now, self.position

    @property
    def clip(self):
        return self._clips[self._clip_index] if self._clips else None

    def play_clips(self, clips, now, recording=False):
        """Snapshot the ready clips so a growing live session cannot extend the queue."""
        # Keep the entire pass so Loop can be enabled halfway through Play all.
        ready = [c for c in clips if c.status(self.tracks, recording) == "Ready"]
        if ready:
            self._clips = ready
            self._clip_index = 0
            self._start_clip(now)

    def _start_clip(self, now, *, keep_angle=False):
        self.live = False
        if not keep_angle:
            self.store = self.tracks[self.clip.angle]
        self.position = self.clip.end if self.speed < 0 else self.clip.start
        self._map_position()
        self.play(now)

    def _advance_clip(self, now):
        if self._clip_index + 1 == len(self._clips) and not self.loop_clips:
            self._clips.clear()
            return
        self._clip_index = (self._clip_index + 1) % len(self._clips)
        # A reviewer may have switched angles to inspect the same action.
        self._start_clip(now, keep_angle=len(self._clips) == 1)

    def remove_clip(self, clip):
        if self.clip == clip:
            self.playing = False
            self._clips.clear()
        elif clip in self._clips:
            index = self._clips.index(clip)
            del self._clips[index]
            if index < self._clip_index:
                self._clip_index -= 1

    def follow_live(self, delay=0.):
        self._clips.clear()
        self.live_delay = delay
        self.live, self.playing = True, False

    def tick(self, now):
        bounds = self.bounds()
        if bounds is None:
            return 0
        if self.live:
            self._follow_live(bounds)
        elif self.playing:
            if self.clip is not None:
                bounds = self.clip.start, self.clip.end
            target = self._anchor_media + (now-self._anchor_wall)*self.speed
            self.position = max(bounds[0], min(target, bounds[1]))
            self._map_position()
            reached_end = target <= bounds[0] if self.speed < 0 else target >= bounds[1]
            if reached_end:
                self.playing = False
                if self.clip is not None:
                    self._advance_clip(now)
        return self.index
