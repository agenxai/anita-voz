import type { LocalAudioTrack, Room } from 'livekit-client';

// Includes an acquired microphone which has not yet finished publication.
// Synchronous stop precedes disconnect and every network request.
export function stopLocalTracks(room: Room, pending?: LocalAudioTrack) {
  const tracks = new Set([
    pending,
    ...Array.from(
      room.localParticipant.trackPublications.values(),
      (publication) => publication.track
    ),
  ]);
  for (const track of tracks) {
    track?.mediaStreamTrack.stop();
    track?.stop();
  }
}
