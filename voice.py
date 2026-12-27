import threading

SAMPLE_RATE = 16000
MAX_SECONDS = 25
MIN_SECONDS = 0.4
SILENCE_RMS = 0.005

# "base.en" (~145 MB once) balances accuracy and speed for English commands.
# Change to "base" if wanna mix in Hindi/Hinglish phrases, or "tiny.en" for a smaller download.
DEFAULT_MODEL_SIZE = "base.en"

INITIAL_PROMPT = (
    "YouTube, Gmail, Amazon, Sidemen, Zerkaa, compare, schedule, draft, "
    "add to cart, checkout, 1080p, 720p, 480p, 144p, fullscreen, rupees"
)


class VoiceRecorder:
    """Click-to-record, click-to-transcribe using sounddevice + local faster-whisper."""

    def __init__(self, model_size=DEFAULT_MODEL_SIZE):
        self.model_size = model_size
        self._lock = threading.Lock()
        self._stream = None
        self._chunks = []
        self._recording = False
        self._transcribing = False
        self._model = None
        self._auto_stop_timer = None

    @property
    def is_recording(self):
        with self._lock:
            return self._recording

    @property
    def is_transcribing(self):
        with self._lock:
            return self._transcribing

    def _cancel_timer(self):
        if self._auto_stop_timer is not None:
            self._auto_stop_timer.cancel()
            self._auto_stop_timer = None

    def start(self, on_auto_stop=None):
        """Start capturing mono 16kHz audio from the default Windows microphone."""
        try:
            import sounddevice as sd
        except ImportError:
            return False, "Missing sounddevice. Run: pip install sounddevice numpy faster-whisper"

        with self._lock:
            if self._recording or self._transcribing:
                return False, "Microphone is already active."
            self._chunks = []

        def _callback(indata, frames, time_info, status):
            with self._lock:
                if self._recording:
                    self._chunks.append(indata.copy())

        try:
            stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                callback=_callback,
            )
            stream.start()
        except Exception as exc:
            return False, f"Could not open microphone: {exc}"

        with self._lock:
            self._stream = stream
            self._recording = True
            if on_auto_stop is not None:
                timer = threading.Timer(MAX_SECONDS, on_auto_stop)
                timer.daemon = True
                timer.start()
                self._auto_stop_timer = timer

        return True, f"Listening (max {MAX_SECONDS}s) — click mic again to stop."

    def stop_and_collect(self):
        """Stop recording and return a 1D float32 numpy array (or None if not recording)."""
        with self._lock:
            if not self._recording:
                return None
            self._recording = False
            self._cancel_timer()
            stream = self._stream
            self._stream = None
            chunks = self._chunks
            self._chunks = []

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        import numpy as np

        if not chunks:
            return np.array([], dtype=np.float32)

        return np.concatenate(chunks, axis=0).flatten().astype(np.float32)

    def _ensure_model(self, on_status=None):
        if self._model is not None:
            return self._model

        from faster_whisper import WhisperModel

        if on_status is not None:
            on_status(
                "transcribing",
                f"Loading voice model ({self.model_size})...",
                "First use downloads the model once — cached locally after that.",
            )
        self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
        return self._model

    def transcribe(self, audio, on_status=None):
        """Transcribe a 1D float32 16kHz numpy array into plain text."""
        import numpy as np

        if audio is None or audio.size < int(SAMPLE_RATE * MIN_SECONDS):
            return "", "Recording was too short — speak for a moment before stopping."

        rms = float(np.sqrt(np.mean(audio ** 2)))
        if rms < SILENCE_RMS:
            return "", "No clear speech detected — check your mic input level."

        with self._lock:
            if self._transcribing:
                return "", "Still transcribing the previous clip."
            self._transcribing = True

        try:
            model = self._ensure_model(on_status=on_status)
            if on_status is not None:
                on_status("transcribing", "Transcribing...", "")

            lang = "en" if self.model_size.endswith(".en") else None
            segments, _info = model.transcribe(
                audio,
                beam_size=1,
                language=lang,
                initial_prompt=INITIAL_PROMPT,
                vad_filter=False,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
            if not text:
                return "", "Could not catch any words — try again closer to the mic."
            return text, None
        except ImportError:
            return "", "Missing faster-whisper. Run: pip install sounddevice numpy faster-whisper"
        except Exception as exc:
            return "", f"Transcription failed: {exc}"
        finally:
            with self._lock:
                self._transcribing = False

    def cancel(self):
        """Stop and discard any active recording (called on app exit)."""
        self.stop_and_collect()