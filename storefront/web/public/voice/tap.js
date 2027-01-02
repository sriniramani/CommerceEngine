// Passes microphone samples to the page. It runs on the audio thread, so it must be its own file.
registerProcessor("tap", class extends AudioWorkletProcessor {
  process([input]) {
    if (input[0]) this.port.postMessage(input[0].slice());
    return true;
  }
});
