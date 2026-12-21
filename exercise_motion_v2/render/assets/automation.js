// window.exerciseMotionAutomation (v2): the programmatic contract used by capture and bake drivers.
// Subset of the legacy API: summary, rendered joints, configure, loop/time/frame range selection
// and export, fixed-rig inspection, and deterministic frame rendering. Each method has one job.
const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);

// Slice a payload to [startFrame, endFrame] (inclusive) keeping every other field intact.
export function slicePayload(payload, startFrame, endFrame) {
  const frames = payload.frames.slice(startFrame, endFrame + 1).map((f, i) => ({ ...f, frameIndex: i }));
  if (!frames.length) throw new Error(`Empty range ${startFrame}-${endFrame}`);
  const timeSec = frames.map(f => f.timeSec), base = timeSec[0];
  return {
    ...payload, frameCount: frames.length,
    frames: frames.map((f, i) => ({ ...f, timeSec: timeSec[i] - base })),
    source: { ...payload.source, frameCount: frames.length, activeStartFrame: frames[0].sourceFrameIndex, activeEndFrame: frames.at(-1).sourceFrameIndex },
    loop: { ...payload.loop, sourceStartFrame: frames[0].sourceFrameIndex, sourceEndFrame: frames.at(-1).sourceFrameIndex, durationSec: frames.at(-1).timeSec - base },
  };
}

export function createAutomation({ payload, playback, viewer }) {
  const range = { start: 0, end: payload.frames.length - 1 };
  const boundedFrame = i => clamp(Math.floor(Number(i) || 0), 0, payload.frames.length - 1);
  const api = {
    apiVersion: 2,
    getPayloadSummary: () => ({
      title: payload.title, fps: payload.fps, frameCount: payload.frames.length, loopable: playback.wrap,
      activeRange: { startFrame: range.start, endFrame: range.end }, availableViews: ["front", "side", "top", "review"],
      selectedView: viewer.state.view,
    }),
    getAvailableBakeOptions: () => [],
    getRenderedSupportSurfaces: () => payload.elevatedSupportSurfaces ?? [],
    getRenderedJointPositions(frameIndex = 0, jointNames = []) {
      const index = boundedFrame(frameIndex);
      const joints = playback.poseAt(index).joints;
      const names = jointNames.length ? jointNames : playback.names;
      return { frameIndex: index, joints: Object.fromEntries(names.filter(n => joints[n]).map(n => [n, joints[n]])) };
    },
    inspectFixedRigFrame(cursor) {
      const pose = playback.poseAt(Number(cursor) || 0);
      return { cursor: pose.cursor, bracket: pose.bracket, joints: pose.joints, unresolvedContacts: pose.unresolvedContacts ?? [] };
    },
    configure(options = {}) { viewer.configure(options); return api.getPayloadSummary(); },
    selectLoop(index) {
      if (Number(index) !== 0 && Number(index) !== -1) throw new Error(`Invalid loop index: ${index}`);
      range.start = 0; range.end = payload.frames.length - 1;
      return api.getPayloadSummary();
    },
    selectFrameRange(startFrame, endFrame) {
      range.start = boundedFrame(startFrame); range.end = boundedFrame(endFrame);
      if (range.end < range.start) throw new Error("Frame range end precedes start");
      return api.getPayloadSummary();
    },
    selectTimeRange(startSeconds, endSeconds) {
      const frame = t => boundedFrame(Math.round(t * payload.fps));
      return api.selectFrameRange(frame(startSeconds), frame(endSeconds));
    },
    exportWearSkeleton: () => slicePayload(payload, range.start, range.end),
    bakeLoop(index) { api.selectLoop(index); return api.exportWearSkeleton(); },
    bakeFrameRange(startFrame, endFrame) { api.selectFrameRange(startFrame, endFrame); return api.exportWearSkeleton(); },
    bakeTimeRange(startSeconds, endSeconds) { api.selectTimeRange(startSeconds, endSeconds); return api.exportWearSkeleton(); },
    async renderFrame(frameIndex, options = {}) {
      return viewer.renderCursor(options.cursor ?? boundedFrame(frameIndex), options.view);
    },
    async renderFrames(frameIndices, options = {}) {
      return frameIndices.map(i => viewer.renderCursor(i, options.view));
    },
  };
  return api;
}
