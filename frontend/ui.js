/* ── Waveform bars ──────────────────────────────────────────────── */
        const waveform = document.getElementById('waveform');
        const BAR_COUNT = 28;
        const bars = [];
        for (let i = 0; i < BAR_COUNT; i++) {
            const bar = document.createElement('div');
            bar.className = 'wave-bar';
            bar.style.height = '3px';
            // Stagger animation delays for a natural look
            const delay = (i / BAR_COUNT) * 1.2;
            bar.style.animationDelay = `${delay}s`;
            waveform.appendChild(bar);
            bars.push(bar);
        }

        /* ── Duration timer ─────────────────────────────────────────────── */
        const durationDisplay = document.getElementById('duration-display');
        let callStartTime = null;
        let durationInterval = null;

        function startDuration() {
            callStartTime = Date.now();
            durationDisplay.style.display = 'block';
            durationInterval = setInterval(() => {
                const elapsed = Math.floor((Date.now() - callStartTime) / 1000);
                const m = String(Math.floor(elapsed / 60)).padStart(2, '0');
                const s = String(elapsed % 60).padStart(2, '0');
                durationDisplay.textContent = `${m}:${s}`;
            }, 1000);
        }

        function stopDuration() {
            clearInterval(durationInterval);
            durationDisplay.style.display = 'none';
            durationDisplay.textContent = '00:00';
        }

        /* ── Waveform helpers ───────────────────────────────────────────── */
        function setWaveformState(state) {
            waveform.className = 'waveform-container ' + state;
        }

        /* ── Status helper ──────────────────────────────────────────────── */
        const statusPill = document.getElementById('status');   /* same id app.js uses */
        const statusTextEl = document.getElementById('status-text');
        const micRing = document.getElementById('mic-ring');
        const callLabel = document.getElementById('call-label');
        const mainCard = document.getElementById('main-card');
        const emptyState = document.getElementById('transcript-empty');
        const _transcriptBox = document.getElementById('transcript');

        /* ── Register UI overrides for app.js hooks ─────────────────────── */
        window._uiUpdateStatus = function(text, className) {
            statusTextEl.textContent = text;
            statusPill.className = 'status-pill ' + className;

            if (className === 'connected') {
                micRing.classList.add('pulsing');
                mainCard.classList.add('active');
                callLabel.textContent = 'Tap to end call';
                setWaveformState('active');
                startDuration();
            } else if (className === '') {
                micRing.classList.remove('pulsing');
                mainCard.classList.remove('active');
                callLabel.textContent = 'Tap to call Sara';
                setWaveformState('idle');
                stopDuration();
            }

            if (text === 'Speaking...') {
                setWaveformState('active agent-speaking');
            } else if (text === 'Listening...' || text === 'Connected') {
                setWaveformState('active');
            }
        };

        window._uiAddTranscript = function(speaker, text) {
            // Hide empty state on first message
            if (emptyState && emptyState.parentNode === _transcriptBox) {
                emptyState.remove();
            }

            const msgDiv = document.createElement('div');
            msgDiv.className = `message ${speaker}`;

            const metaDiv = document.createElement('div');
            metaDiv.className = 'message-meta';

            const avatar = document.createElement('div');
            avatar.className = 'message-avatar';
            avatar.textContent = speaker === 'user' ? '🧑' : '🤖';

            const labelEl = document.createElement('span');
            labelEl.textContent = speaker === 'user' ? 'You' : 'Sara';

            metaDiv.appendChild(avatar);
            metaDiv.appendChild(labelEl);

            const bubble = document.createElement('div');
            bubble.className = 'bubble';
            bubble.textContent = text;

            msgDiv.appendChild(metaDiv);
            msgDiv.appendChild(bubble);

            _transcriptBox.appendChild(msgDiv);
            _transcriptBox.scrollTop = _transcriptBox.scrollHeight;
        };
