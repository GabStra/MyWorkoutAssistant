// Contact solving hook. Legacy solves foot/hand contact between rig keys (native heel/toe
// material points, rolling episodes, mirrored legs, ~900 lines). That solver is NOT ported yet:
// this module only exposes the stable extension point so playback.js has one place to call.
// `applyContacts(rig, pose, first, last, alpha)` must return a pose of the same shape.
export const CONTACT_SOLVER_PORTED = false;

export function applyContacts(rig, pose, first, last, alpha) {
  const tracks = rig.contactFootTracks;
  if (tracks && alpha !== 0) pose.unresolvedContacts = Object.keys(tracks).filter(k => k === "left" || k === "right");
  return pose;  // unresolved contacts are reported, never silently hidden
}
