/*
 * The short tone a match plays when the Frame has shown the last press, so the pad works without looking
 * at the phone (decision 0048 §5). Started from a press, as browsers require; a phone set to silent keeps
 * it silent.
 */
const HERTZ = 660;
const SECONDS = 0.06;
const LOUDNESS = 0.08;
let audio: AudioContext | null = null;

/** Call in the press itself: a browser lets sound start only from one. */
export function readyTone(): void {
  try {
    audio ??= new AudioContext();
    void audio.resume();
  } catch {
    audio = null;               // no sound here: the buttons still say when they are ready
  }
}

export function playTone(): void {
  if (audio === null || audio.state !== "running") return;
  const tone = audio.createOscillator();
  const level = audio.createGain();
  tone.frequency.value = HERTZ;
  level.gain.setValueAtTime(LOUDNESS, audio.currentTime);
  level.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + SECONDS);
  tone.connect(level).connect(audio.destination);
  tone.start();
  tone.stop(audio.currentTime + SECONDS);
}
