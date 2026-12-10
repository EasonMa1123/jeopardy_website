let pollInterval;
let canBuzz = false;
let isCurrentBuzzer = false;
let serverTimeOffsetMs = 0;
let lastQuestionId = null; // Track last question ID to preserve audio
let audioState = { currentTime: 0, wasPlaying: false }; // Preserve audio state

// Global function for submitting answers (accessible from MC options)
async function submitAnswer(answerText) {
    if (!answerText || !answerText.trim()) {
        alert('Please enter an answer');
        return;
    }
    
    try {
        const response = await fetch('/player/submit_answer', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ answer_text: answerText.trim() })
        });
        
        const data = await response.json();
        
        if (data.success) {
            if (data.is_correct) {
                alert('Correct! +$' + (data.value || ''));
            } else {
                alert('Incorrect. Passing to next player...');
            }
            const answerInput = document.getElementById('answerInput');
            if (answerInput) answerInput.value = '';
            // State will update via polling
        } else {
            alert('Error: ' + (data.error || 'Could not submit answer'));
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Error submitting answer');
    }
}

document.addEventListener('DOMContentLoaded', function() {
    setupEventListeners();
    startPolling();
    initWakeLock();
});

// Screen Wake Lock API to prevent device from going idle
let wakeLock = null;

async function initWakeLock() {
    if ('wakeLock' in navigator) {
        try {
            wakeLock = await navigator.wakeLock.request('screen');
            wakeLock.addEventListener('release', () => {
                console.log('Wake Lock was released');
            });
        } catch (err) {
            console.error('Wake Lock error:', err);
        }
    }
}

// Re-acquire wake lock when page becomes visible again
document.addEventListener('visibilitychange', async () => {
    if (document.visibilityState === 'visible' && 'wakeLock' in navigator) {
        try {
            if (wakeLock === null) {
                wakeLock = await navigator.wakeLock.request('screen');
            }
        } catch (err) {
            console.error('Wake Lock error:', err);
        }
    }
});

function setupEventListeners() {
    const buzzerBtn = document.getElementById('buzzerBtn');
    const buzzerStatus = document.getElementById('buzzerStatus');
    const submitAnswerBtn = document.getElementById('submitAnswerBtn');
    const answerInput = document.getElementById('answerInput');
    
    buzzerBtn.addEventListener('click', async () => {
        if (!canBuzz) return;
        const pressedAtMs = Math.round(Date.now() + serverTimeOffsetMs);
        canBuzz = false;
        buzzerBtn.disabled = true;
        buzzerBtn.textContent = 'BUZZ RECORDED';
        
        try {
            const response = await fetch('/player/buzz', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ pressed_at_ms: pressedAtMs })
            });
            
            const data = await response.json();
            
            if (data.success) {
                buzzerStatus.textContent = data.status === 'queued'
                    ? 'Buzz recorded — you are in the queue.'
                    : 'Buzz recorded — comparing press times.';
                buzzerBtn.classList.add('active');
            } else {
                canBuzz = true;
                alert('Error: ' + (data.error || 'Could not buzz in'));
            }
        } catch (error) {
            canBuzz = true;
            console.error('Error:', error);
            alert('Error buzzing in');
        }
    });
    
    if (submitAnswerBtn) {
        submitAnswerBtn.addEventListener('click', async () => {
            const answer = answerInput.value.trim();
            await submitAnswer(answer);
        });
    }
    
    // Allow Enter key to submit answer
    if (answerInput) {
        answerInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                submitAnswerBtn.click();
            }
        });
    }
}

function startPolling() {
    pollInterval = setInterval(async () => {
        try {
            const requestStartedAt = Date.now();
            const response = await fetch(`/player/game_state/${roomCode}`);
            const data = await response.json();
            const responseReceivedAt = Date.now();
            
            if (data.error) {
                if (data.game_ended) {
                    alert('The game has ended. You will be redirected.');
                    window.location.href = '/player/join';
                    return;
                }
                console.error('Polling error:', data.error);
                return;
            }

            if (Number.isFinite(data.server_time_ms)) {
                serverTimeOffsetMs = data.server_time_ms - (requestStartedAt + responseReceivedAt) / 2;
            }
            
            updateGameState(data);
        } catch (error) {
            console.error('Polling error:', error);
        }
    }, 500); // Poll every 500ms for near real-time updates
}

function updateGameState(state) {
    // Update current question display
    const currentQuestionDisplay = document.getElementById('currentQuestionDisplay');
    const buzzerSection = document.getElementById('buzzerSection');
    const answerSection = document.getElementById('answerSection');
    const buzzerBtn = document.getElementById('buzzerBtn');
    const buzzerStatus = document.getElementById('buzzerStatus');
    
    if (state.current_question) {
        const question = state.current_question;
        
        // Preserve audio playback state to prevent flashing
        // Only preserve if it's the same question
        const isSameQuestion = lastQuestionId === question.id;
        let currentTime = 0;
        let wasPlaying = false;
        
        if (isSameQuestion && question.audio_path) {
            // Same question - preserve audio state
            const existingAudio = currentQuestionDisplay.querySelector('audio');
            if (existingAudio) {
                // Check if audio path matches by extracting filename from src
                const audioSrc = existingAudio.querySelector('source')?.src || existingAudio.src || '';
                const expectedPath = `/uploads/${question.audio_path}`;
                if (audioSrc.includes(question.audio_path) || audioSrc.endsWith(expectedPath)) {
                    currentTime = existingAudio.currentTime || audioState.currentTime;
                    wasPlaying = !existingAudio.paused || audioState.wasPlaying;
                    // Update stored state
                    audioState.currentTime = currentTime;
                    audioState.wasPlaying = wasPlaying;
                }
            } else {
                // Use stored state if audio element exists but we haven't recreated it yet
                currentTime = audioState.currentTime;
                wasPlaying = audioState.wasPlaying;
            }
        } else {
            // Different question - reset audio state
            audioState = { currentTime: 0, wasPlaying: false };
        }
        
        lastQuestionId = question.id;
        
        let imageHtml = '';
        let audioHtml = '';
        
        if (question.image_path) {
            imageHtml = `<div class="question-media"><img src="/uploads/${question.image_path}" alt="Question Image" style="max-width: 100%; max-height: 300px; margin: 10px 0;"></div>`;
        }
        
        if (question.audio_path) {
            audioHtml = `<div class="question-media"><audio id="currentQuestionAudio" controls style="width: 100%; margin: 10px 0;"><source src="/uploads/${question.audio_path}" type="audio/mpeg">Your browser does not support the audio element.</audio></div>`;
        }
        
        currentQuestionDisplay.innerHTML = `
            <div class="current-question">
                <div class="question-header">
                    <span class="category">${question.category}</span>
                    <span class="value">$${question.value}</span>
                </div>
                <div class="question-text">${question.question_text}</div>
                ${imageHtml}
                ${audioHtml}
            </div>
        `;
        
        // Restore audio playback state after a short delay to ensure element is ready
        if (audioHtml && isSameQuestion && (currentTime > 0 || audioState.currentTime > 0)) {
            const audio = currentQuestionDisplay.querySelector('#currentQuestionAudio');
            if (audio) {
                const timeToRestore = currentTime || audioState.currentTime;
                const shouldPlay = wasPlaying || audioState.wasPlaying;
                
                // Wait for audio to be ready
                audio.addEventListener('loadedmetadata', () => {
                    audio.currentTime = timeToRestore;
                    if (shouldPlay) {
                        audio.play().catch(() => {}); // Ignore play errors
                    }
                }, { once: true });
                
                // Also try immediately (in case metadata is already loaded)
                if (audio.readyState >= 1) {
                    audio.currentTime = timeToRestore;
                    if (shouldPlay) {
                        audio.play().catch(() => {}); // Ignore play errors
                    }
                }
            }
        }
        
        if (state.is_current_buzzer) {
            buzzerSection.style.display = 'none';
            answerSection.style.display = 'block';
            isCurrentBuzzer = true;

            const typeAnswerInput = document.getElementById('typeAnswerInput');
            const mcAnswerInput = document.getElementById('mcAnswerInput');
            const mcOptionsList = document.getElementById('mcOptionsList');

            if (question.question_type === 'multiple_choice' && question.options_list && question.options_list.length > 0) {
                typeAnswerInput.style.display = 'none';
                mcAnswerInput.style.display = 'block';
                mcOptionsList.innerHTML = '';
                const labels = ['A', 'B', 'C', 'D', 'E', 'F'];
                question.options_list.forEach((option, index) => {
                    const optionDiv = document.createElement('div');
                    optionDiv.className = 'mc-option';
                    optionDiv.innerHTML = `<span class="mc-label">${labels[index]}.</span> ${option}`;
                    optionDiv.dataset.option = option;
                    optionDiv.addEventListener('click', function() {
                        document.querySelectorAll('.mc-option').forEach(opt => opt.classList.remove('selected'));
                        this.classList.add('selected');
                        setTimeout(() => submitAnswer(option), 300);
                    });
                    mcOptionsList.appendChild(optionDiv);
                });
            } else {
                typeAnswerInput.style.display = 'block';
                mcAnswerInput.style.display = 'none';
            }
        } else {
            isCurrentBuzzer = false;
            answerSection.style.display = 'none';
            canBuzz = false;
            buzzerSection.style.display = 'block';

            if (state.buzz_status === 'pending') {
                buzzerBtn.disabled = true;
                buzzerBtn.textContent = 'BUZZ RECORDED';
                buzzerStatus.textContent = 'Comparing synchronized press times...';
            } else if (state.buzz_status === 'queued') {
                buzzerBtn.disabled = true;
                buzzerBtn.textContent = 'IN QUEUE';
                buzzerStatus.textContent = 'You will answer if earlier buzzers are incorrect.';
            } else if (state.countdown_remaining_ms > 0) {
                buzzerBtn.disabled = true;
                buzzerBtn.textContent = 'WAIT...';
                buzzerStatus.textContent = `Buzzer opens in ${(state.countdown_remaining_ms / 1000).toFixed(1)}s`;
            } else if (state.can_buzz) {
                buzzerBtn.disabled = false;
                buzzerBtn.textContent = state.game.current_buzzer_player_id ? 'BUZZ IN (JOIN QUEUE)' : 'BUZZ IN';
                buzzerStatus.textContent = state.game.current_buzzer_player_id
                    ? 'Someone is answering. Buzz now to join the queue.'
                    : `Time remaining: ${(state.window_remaining_ms / 1000).toFixed(1)}s`;
                canBuzz = true;
            } else if (state.buzzer_expired) {
                buzzerBtn.disabled = true;
                buzzerBtn.textContent = 'BUZZER CLOSED';
                buzzerStatus.textContent = `Next window opens in ${(state.reopen_remaining_ms / 1000).toFixed(1)}s`;
            } else if (state.game.current_buzzer_player_id) {
                buzzerBtn.disabled = true;
                buzzerBtn.textContent = 'WAIT...';
                buzzerStatus.textContent = 'Someone is answering.';
            } else {
                buzzerBtn.disabled = true;
                buzzerBtn.textContent = 'BUZZ IN';
                buzzerStatus.textContent = 'Waiting for the next buzzer window.';
            }
        }
    } else {
        // No active question - show last correct player if available
        let lastPlayerHtml = '';
        if (state.last_correct_player) {
            lastPlayerHtml = `<div class="last-correct-player" style="margin-top: 15px; padding: 15px; background: #d4edda; border-radius: 5px; color: #155724; border: 2px solid #28a745;">
                <strong>Last correct answer:</strong> ${state.last_correct_player.name} (Score: $${state.last_correct_player.score})
                <br><small>This player can choose the next question</small>
            </div>`;
        }
        currentQuestionDisplay.innerHTML = `<p>Waiting for host to start a question...</p>${lastPlayerHtml}`;
        buzzerSection.style.display = 'none';
        answerSection.style.display = 'none';
        canBuzz = false;
        isCurrentBuzzer = false;
    }
    
    // Update player score
    if (state.player) {
        document.getElementById('playerScore').textContent = '$' + state.player.score;
    }
    
    // Update leaderboard
    const leaderboardList = document.getElementById('leaderboardList');
    leaderboardList.innerHTML = '';
    if (state.players && state.players.length > 0) {
        state.players.forEach(player => {
            const item = document.createElement('div');
            item.className = 'leaderboard-item';
            if (player.id === state.player.id) {
                item.classList.add('current-player');
            }
            item.innerHTML = `
                <span>${player.name}</span>
                <span>$${player.score}</span>
            `;
            leaderboardList.appendChild(item);
        });
    }
}

// Clean up on page unload
window.addEventListener('beforeunload', () => {
    if (pollInterval) {
        clearInterval(pollInterval);
    }
});

