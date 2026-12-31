# A call's ears and voice

- **The call's ears and voice** (#307, `opq_voice`): with a Groq key the PC hears them (Groq's Whisper, free tier);
  without it, at the weekly cap, or on a failure, the phone's recogniser. Your sentences are read by the phone's own
  voice (their word, 27 Nov), or by Piper on the PC if they pick it; never a paid voice. A sentence in Urdu script gets
  the phone's Urdu voice. If they say the call hears or sounds badly: `q call doctor` (the key file, one round trip with
  timings), then Settings › Phone › Call ears and voice. The key goes in `~/.config/varys/voice.env` (600):
  that is their step, never yours to paste.
