import assert from 'node:assert/strict';
import { test } from 'node:test';
import { stopLocalTracks } from '../lib/hangup.ts';

test('hangup stops every local device synchronously before a server request can settle', async () => {
  const tracks = [0, 1].map(() => ({
    state: 'live',
    mediaStreamTrack: {
      readyState: 'live',
      stop() {
        this.readyState = 'ended';
      },
    },
    stop() {
      this.state = 'ended';
    },
  }));
  const pending = {
    state: 'live',
    mediaStreamTrack: {
      readyState: 'live',
      stop() {
        this.readyState = 'ended';
      },
    },
    stop() {
      this.state = 'ended';
    },
  };
  const room = {
    localParticipant: {
      trackPublications: new Map(tracks.map((track, index) => [index, { track }])),
    },
  };
  stopLocalTracks(room, pending);
  assert.equal(pending.state, 'ended');
  assert.equal(pending.mediaStreamTrack.readyState, 'ended');
  // No await or backend is required to free these devices.
  assert.ok(
    tracks.every(
      (track) => track.state === 'ended' && track.mediaStreamTrack.readyState === 'ended'
    )
  );
  stopLocalTracks(room, pending);
  assert.ok(tracks.every((track) => track.mediaStreamTrack.readyState === 'ended'));
});
