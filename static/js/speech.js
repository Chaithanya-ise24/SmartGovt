var _audio = null, _queue = [], _statusCb = null;

function _isKannada(text) { return /[\u0C80-\u0CFF]/.test(text); }

function _split(text, max) {
  var parts = text.replace(/\s+/g, " ").match(/[^.!?।]+[.!?।]*/g) || [text];
  var chunks = [], cur = "";
  parts.forEach(function (p) {
    p = p.trim();
    if (!p) return;
    if ((cur + " " + p).trim().length <= max) { cur = (cur + " " + p).trim(); return; }
    if (cur) chunks.push(cur);
    while (p.length > max) { chunks.push(p.slice(0, max)); p = p.slice(max); }
    cur = p;
  });
  if (cur) chunks.push(cur);
  return chunks;
}

function _status(s) { if (_statusCb) _statusCb(s); }

function stopSpeaking() {
  _queue = [];
  if (_audio) { _audio.pause(); _audio = null; }
  try { speechSynthesis.cancel(); } catch (e) {}
  _status("stopped");
}

function _playNext() {
  if (!_queue.length) { _audio = null; _status("done"); return; }
  var chunk = _queue.shift();
  _audio = new Audio("/student/tts?text=" + encodeURIComponent(chunk));
  _audio.onended = _playNext;
  _audio.onerror = function () { _queue = []; _audio = null; _status("error"); };
  _status("playing");
  _audio.play().catch(function () { _queue = []; _status("error"); });
}

// Kannada goes through the server (/student/tts); English uses the browser voice.
function speak(text, lang, onStatus) {
  stopSpeaking();
  _statusCb = onStatus || null;
  text = (text || "").trim();
  if (!text) return;
  if (_isKannada(text)) {
    _queue = _split(text, 150);
    _status("loading");
    _playNext();
    return;
  }
  try {
    var u = new SpeechSynthesisUtterance(text);
    u.lang = "en-IN";
    u.onend = function () { _status("done"); };
    u.onerror = function () { _status("error"); };
    _status("playing");
    speechSynthesis.speak(u);
  } catch (e) { _status("error"); }
}

// Voice typing (Chrome / Edge)
function listen(onResult, lang) {
  var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { alert("Voice typing works in Chrome or Edge."); return; }
  var r = new SR();
  r.lang = (lang === "kn" || lang === "kn-IN") ? "kn-IN" : "en-IN";
  r.interimResults = false;
  r.onresult = function (e) { onResult(e.results[0][0].transcript); };
  r.start();
}