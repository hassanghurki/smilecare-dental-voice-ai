let ws;
let audioContext;
let processor;
let mediaStream;
let playbackContext;

const callButton = document.getElementById('call-button');
const statusBadge = document.getElementById('status');
const statusText = document.getElementById('status-text');
const transcriptBox = document.getElementById('transcript');

let isConnected = false;
let audioQueue = [];
let isPlaying = false;

// ── Barge-in: track the currently playing audio source so we can stop it ──
let currentSource = null;   // the AudioBufferSourceNode currently playing
let isAgentSpeaking = false; // true while agent audio is playing

// Determine WebSocket URL based on current host
const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
const wsUrl = `${protocol}//${window.location.host}/ws/browser`;

callButton.addEventListener('click', toggleCall);

async function toggleCall() {
    if (isConnected) {
        stopCall();
    } else {
        // Must create/resume the AudioContext synchronously during the click event
        if (!playbackContext) {
            playbackContext = new (window.AudioContext || window.webkitAudioContext)();
        }
        if (playbackContext.state === 'suspended') {
            playbackContext.resume();
        }
        await startCall();
    }
}

async function startCall() {
    try {
        updateStatus('Connecting...', '');

        // 1. Get Microphone Access
        mediaStream = await navigator.mediaDevices.getUserMedia({
            audio: {
                channelCount: 1,
                sampleRate: 16000 // Match deepgram config
            }
        });

        // 2. Open WebSocket
        ws = new WebSocket(wsUrl);
        ws.binaryType = 'arraybuffer'; // We will receive raw MP3 bytes

        ws.onopen = () => {
            updateStatus('Connecting...', '');
            // Don't start streaming mic yet — wait for 'connected' event from server
            // so we don't send audio before Deepgram is ready
        };

        ws.onmessage = async (event) => {
            if (typeof event.data === 'string') {
                // It's a JSON payload (transcript or metadata)
                const data = JSON.parse(event.data);

                if (data.event === 'connected') {
                    // Deepgram is ready — start streaming mic audio now
                    callButton.textContent = '📵';  // end-call icon
                    callButton.classList.add('active-call');
                    isConnected = true;
                    transcriptBox.style.display = 'block';
                    transcriptBox.innerHTML = '';
                    updateStatus('Connected', 'connected');
                    startStreaming();
                }

                if (data.event === 'transcript') {
                    addTranscript(data.speaker, data.text);

                    // ── Barge-in detection ───────────────────────────────────
                    // If the USER spoke while the agent was still playing audio,
                    // immediately stop all audio and signal the server.
                    if (data.speaker === 'user' && isAgentSpeaking) {
                        bargeIn(false); // Do not signal server; server already knows user spoke and started next turn
                    }
                }

                if (data.event === 'error') {
                    // Show a visible error banner in the UI for TTS/API key failures
                    updateStatus('⚠️ Voice error: ' + data.message, 'error');
                    console.error('Backend error:', data.message);
                }
            } else {
                // It's binary audio (MP3 from ElevenLabs)
                const arrayBuffer = event.data;
                audioQueue.push(arrayBuffer);
                if (!isPlaying) {
                    playNextAudio();
                }
            }
        };

        ws.onclose = () => {
            stopCall();
        };

        ws.onerror = (error) => {
            console.error('WebSocket Error:', error);
            updateStatus('Error connecting', 'error');
            stopCall();
        };

    } catch (err) {
        console.error('Error starting call:', err);
        updateStatus('Microphone denied or error', 'error');
    }
}

/**
 * bargeIn() — called when the user starts speaking while the agent is still playing.
 * Immediately silences the agent and tells the server to cancel the in-flight reply.
 */
function bargeIn(signalServer = true) {
    // Stop the currently playing audio clip
    if (currentSource) {
        try { currentSource.stop(); } catch (e) {}
        currentSource = null;
    }
    // Clear any queued audio chunks that haven't started yet
    audioQueue = [];
    isPlaying = false;
    isAgentSpeaking = false;
    updateStatus('Listening...', 'connected');

    // Tell the backend to cancel any in-flight LLM/TTS task for this session
    if (signalServer && ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ event: 'barge_in' }));
    }
}

function startStreaming() {
    audioContext = new (window.AudioContext || window.webkitAudioContext)({
        sampleRate: 16000
    });

    const source = audioContext.createMediaStreamSource(mediaStream);
    // Create a ScriptProcessorNode to get raw PCM data
    processor = audioContext.createScriptProcessor(4096, 1, 1);

    source.connect(processor);
    processor.connect(audioContext.destination);

    processor.onaudioprocess = (e) => {
        if (ws && ws.readyState === WebSocket.OPEN) {
            const inputData = e.inputBuffer.getChannelData(0);

            // Convert Float32Array (-1.0 to 1.0) to Int16Array (-32768 to 32767)
            const pcm16 = new Int16Array(inputData.length);
            for (let i = 0; i < inputData.length; i++) {
                pcm16[i] = Math.max(-1, Math.min(1, inputData[i])) * 0x7FFF;
            }

            ws.send(pcm16.buffer);
        }
    };
}

async function playNextAudio() {
    if (audioQueue.length === 0) {
        isPlaying = false;
        isAgentSpeaking = false;
        updateStatus('Connected', 'connected');
        return;
    }

    isPlaying = true;
    isAgentSpeaking = true;
    const mp3Buffer = audioQueue.shift();

    try {
        // Use the global playbackContext created during the click gesture
        const audioBuffer = await playbackContext.decodeAudioData(mp3Buffer);

        const source = playbackContext.createBufferSource();
        source.buffer = audioBuffer;
        source.connect(playbackContext.destination);

        currentSource = source;  // track so bargeIn() can stop it
        source.start(0);
        updateStatus('Speaking...', 'connected');

        source.onended = () => {
            currentSource = null;
            playNextAudio(); // play the next chunk if it arrived
        };
    } catch (e) {
        console.error("Error decoding/playing audio:", e);
        currentSource = null;
        updateStatus('Audio Playback Error', 'error');
        playNextAudio();
    }
}

function stopCall() {
    isConnected = false;
    callButton.textContent = '🎤';  // restore mic icon
    callButton.classList.remove('active-call');
    updateStatus('Disconnected', '');

    // Stop any playing audio
    if (currentSource) {
        try { currentSource.stop(); } catch (e) {}
        currentSource = null;
    }
    isAgentSpeaking = false;

    if (ws) {
        ws.close();
        ws = null;
    }

    if (processor) {
        processor.disconnect();
        processor = null;
    }

    if (audioContext) {
        audioContext.close();
        audioContext = null;
    }

    if (mediaStream) {
        mediaStream.getTracks().forEach(track => track.stop());
        mediaStream = null;
    }

    audioQueue = [];
    isPlaying = false;
}

function updateStatus(text, className) {
    // Allow the UI layer to override this function for richer visuals
    if (typeof window._uiUpdateStatus === 'function') {
        return window._uiUpdateStatus(text, className);
    }
    statusText.textContent = text;
    statusBadge.className = 'status-badge ' + className;
}
window.updateStatus = updateStatus;

function addTranscript(speaker, text) {
    // Allow the UI layer to override this function for richer visuals
    if (typeof window._uiAddTranscript === 'function') {
        return window._uiAddTranscript(speaker, text);
    }
    const div = document.createElement('div');
    div.className = `message ${speaker}`;

    const sender = document.createElement('span');
    sender.className = 'sender';
    sender.textContent = speaker === 'user' ? 'You:' : 'Sara:';

    const content = document.createElement('span');
    content.textContent = text;

    div.appendChild(sender);
    div.appendChild(content);

    transcriptBox.appendChild(div);
    transcriptBox.scrollTop = transcriptBox.scrollHeight;
}
window.addTranscript = addTranscript;
