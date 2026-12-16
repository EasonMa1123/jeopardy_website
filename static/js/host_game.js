let pollInterval = null;
let pollInFlight = false;
let currentBuzzerPlayerId = null;
let lastAnswerKey = null;
let lastQuestionId = null;
let audioState = { currentTime: 0, wasPlaying: false };

function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

document.addEventListener('DOMContentLoaded', function() {
    setupEventListeners();
    startPolling();
    initWakeLock();
});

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
    document.querySelectorAll('.question-card').forEach(card => {
        card.addEventListener('click', function() {
            if (this.dataset.answered === 'true') return;
            const questionId = this.dataset.questionId;
            showQuestionPopup(questionId);
        });
    });

    const toggleJoiningBtn = document.getElementById('toggleJoiningBtn');
    if (toggleJoiningBtn) {
        toggleJoiningBtn.addEventListener('click', toggleJoining);
    }

    const skipPlayerBtn = document.getElementById('skipPlayerBtn');
    if (skipPlayerBtn) {
        skipPlayerBtn.addEventListener('click', skipPlayer);
    }

    const closeQuestionBtn = document.getElementById('closeQuestionBtn');
    if (closeQuestionBtn) {
        closeQuestionBtn.addEventListener('click', closeQuestion);
    }

    const markCorrectBtn = document.getElementById('markCorrectBtn');
    if (markCorrectBtn) {
        markCorrectBtn.addEventListener('click', () => submitHostAnswer(true));
    }

    const markWrongBtn = document.getElementById('markWrongBtn');
    if (markWrongBtn) {
        markWrongBtn.addEventListener('click', () => submitHostAnswer(false));
    }

    document.getElementById('restartGameBtn').addEventListener('click', async () => {
        if (confirm('Are you sure you want to restart this game? All scores and question answers will be reset.')) {
            try {
                const response = await fetch(`/host/restart_game/${gameId}`, {
                    method: 'POST'
                });
                const data = await response.json();
                if (data.success) {
                    alert('Game restarted. All scores and answers have been reset.');
                    window.location.reload();
                } else {
                    alert('Error restarting game: ' + (data.error || 'Unknown error'));
                }
            } catch (error) {
                console.error('Error:', error);
                alert('Error restarting game');
            }
        }
    });

    document.getElementById('endGameBtn').addEventListener('click', async () => {
        if (confirm('Are you sure you want to end this game? All players will be kicked out.')) {
            try {
                const response = await fetch(`/host/end_game/${gameId}`, {
                    method: 'POST'
                });
                const data = await response.json();
                if (data.success) {
                    alert('Game ended. All players have been kicked out.');
                    window.location.reload();
                } else {
                    alert('Error ending game: ' + (data.error || 'Unknown error'));
                }
            } catch (error) {
                console.error('Error:', error);
                alert('Error ending game');
            }
        }
    });

    const questionModal = document.getElementById('questionModal');
    const questionModalClose = questionModal.querySelector('.close');
    questionModalClose.addEventListener('click', () => {
        questionModal.style.display = 'none';
    });

    window.addEventListener('click', (e) => {
        if (e.target === questionModal) {
            questionModal.style.display = 'none';
        }
    });
}

async function toggleJoining() {
    try {
        const response = await fetch('/host/toggle_joining', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ room_code: roomCode })
        });
        const data = await response.json();
        if (data.success) {
            updateJoiningButton(data.joining_locked);
        } else {
            alert('Error toggling joining: ' + (data.error || 'Unknown error'));
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Error toggling joining');
    }
}

function updateJoiningButton(joiningLocked) {
    const btn = document.getElementById('toggleJoiningBtn');
    if (!btn) return;
    if (joiningLocked) {
        btn.textContent = 'Unlock Joining';
        btn.className = 'btn btn-warning';
    } else {
        btn.textContent = 'Lock Joining';
        btn.className = 'btn btn-secondary';
    }
}

async function skipPlayer() {
    try {
        const response = await fetch('/host/skip_player', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ room_code: roomCode })
        });
        const data = await response.json();
        if (!data.success) {
            alert('Error skipping player: ' + (data.error || 'Unknown error'));
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Error skipping player');
    }
}

async function closeQuestion() {
    try {
        const response = await fetch('/host/close_question', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ room_code: roomCode })
        });
        const data = await response.json();
        if (!data.success) {
            alert('Error closing question: ' + (data.error || 'Unknown error'));
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Error closing question');
    }
}

async function submitHostAnswer(isCorrect) {
    try {
        const response = await fetch('/host/submit_answer', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ room_code: roomCode, is_correct: isCorrect })
        });
        const data = await response.json();
        if (!data.success) {
            alert('Error: ' + (data.error || 'Action failed'));
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Error submitting answer decision');
    }
}

async function kickPlayer(playerId, playerName) {
    if (!confirm(`Are you sure you want to kick ${playerName}?`)) return;
    try {
        const response = await fetch('/host/kick_player', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ player_id: playerId })
        });
        const data = await response.json();
        if (!data.success) {
            alert('Error kicking player: ' + (data.error || 'Unknown error'));
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Error kicking player');
    }
}

async function showQuestionPopup(questionId) {
    const card = document.querySelector(`[data-question-id="${questionId}"]`);
    const category = card ? card.dataset.category : '';
    const value = card ? card.dataset.value : '';

    const modal = document.getElementById('questionModal');
    const modalContent = document.getElementById('questionModalContent');

    try {
        const response = await fetch(`/host/get_question/${questionId}`);
        const data = await response.json();

        if (data.success) {
            const question = data.question;
            let optionsHtml = '';

            if (question.question_type === 'multiple_choice' && question.options_list) {
                const labels = ['A', 'B', 'C', 'D', 'E', 'F'];
                optionsHtml = '<div class="mc-options-display"><p><strong>Options:</strong></p>';
                question.options_list.forEach((option, index) => {
                    const isCorrect = (question.correct_option_index === index);
                    const labelStr = `${labels[index]}. ${escapeHtml(option)}${isCorrect ? ' <strong>(correct)</strong>' : ''}`;
                    optionsHtml += `<div class="mc-option-display">${labelStr}</div>`;
                });
                optionsHtml += '</div>';
            }

            let imageHtml = '';
            let audioHtml = '';

            if (question.image_path) {
                imageHtml = `<div class="question-media"><img src="/uploads/${escapeHtml(question.image_path)}" alt="Question Image" style="max-width: 100%; max-height: 400px; margin: 10px 0;"></div>`;
            }

            if (question.audio_path) {
                audioHtml = `<div class="question-media"><audio controls style="width: 100%; margin: 10px 0;"><source src="/uploads/${escapeHtml(question.audio_path)}" type="audio/mpeg">Your browser does not support the audio element.</audio></div>`;
            }

            let altAnsHtml = '';
            if (question.alternate_answers) {
                altAnsHtml = `<div style="font-size:0.9rem; color:#666;"><strong>Alternates:</strong> ${escapeHtml(question.alternate_answers)}</div>`;
            }

            modalContent.innerHTML = `
                <h2>${escapeHtml(category)} - $${escapeHtml(value)}</h2>
                <div class="question-text-large">${escapeHtml(question.question_text)}</div>
                ${imageHtml}
                ${audioHtml}
                ${optionsHtml}
                <div id="answerDisplay" style="display: none;">
                    <div class="answer-text-large"><strong>Answer:</strong> ${escapeHtml(question.answer)}</div>
                    ${altAnsHtml}
                </div>
                <div class="question-popup-actions">
                    <button id="startQuestionBtn" class="btn btn-primary">Start Question</button>
                    <button id="showAnswerBtn" class="btn btn-secondary">Show Answer</button>
                </div>
            `;

            modal.style.display = 'block';

            document.getElementById('startQuestionBtn').addEventListener('click', async () => {
                await startQuestion(questionId);
                modal.style.display = 'none';
            });

            document.getElementById('showAnswerBtn').addEventListener('click', () => {
                document.getElementById('answerDisplay').style.display = 'block';
            });
        } else {
            alert('Error loading question: ' + (data.error || 'Unknown error'));
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Error loading question');
    }
}

async function startQuestion(questionId) {
    try {
        const response = await fetch('/host/start_question', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ question_id: questionId, room_code: roomCode })
        });

        const data = await response.json();

        if (!response.ok || !data.success) {
            alert('Cannot start question: ' + (data.error || 'Unknown error'));
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Error starting question');
    }
}

function startPolling() {
    pollInterval = setInterval(async () => {
        if (pollInFlight) return;
        pollInFlight = true;
        try {
            const response = await fetch(`/host/game_state/${roomCode}`);
            if (response.status === 401) {
                alert('Session expired or not logged in.');
                clearInterval(pollInterval);
                return;
            }
            const data = await response.json();
            if (data.error) {
                console.error('Polling error:', data.error);
                return;
            }
            updateGameState(data);
        } catch (error) {
            console.error('Polling error:', error);
        } finally {
            pollInFlight = false;
        }
    }, 500);
}

function updateGameState(state) {
    if (state.game && state.game.joining_locked !== undefined) {
        updateJoiningButton(state.game.joining_locked);
    }

    if (state.questions) {
        state.questions.forEach(q => {
            const card = document.querySelector(`[data-question-id="${q.id}"]`);
            if (card) {
                if (q.is_answered) {
                    card.dataset.answered = 'true';
                    if (!card.querySelector('.question-status.answered')) {
                        const statusDiv = document.createElement('div');
                        statusDiv.className = 'question-status answered';
                        statusDiv.textContent = 'Answered';
                        if (q.answered_by_name) {
                            const byDiv = document.createElement('div');
                            byDiv.className = 'answered-by';
                            byDiv.textContent = `By: ${q.answered_by_name}`;
                            card.appendChild(byDiv);
                        }
                        card.appendChild(statusDiv);
                    }
                } else {
                    card.dataset.answered = 'false';
                    const statusDiv = card.querySelector('.question-status.answered');
                    if (statusDiv) statusDiv.remove();
                    const byDiv = card.querySelector('.answered-by');
                    if (byDiv) byDiv.remove();
                }
            }
        });
    }

    const currentQuestionDisplay = document.getElementById('currentQuestionDisplay');
    if (state.current_question) {
        const question = state.current_question;
        let answerHtml = '';
        if (question.is_answered && question.answer) {
            answerHtml = `<div class="answer-text">Answer: ${escapeHtml(question.answer)}</div>`;
        }

        const isSameQuestion = lastQuestionId === question.id;
        let currentTime = 0;
        let wasPlaying = false;

        if (isSameQuestion && question.audio_path) {
            const existingAudio = currentQuestionDisplay.querySelector('audio');
            if (existingAudio) {
                const audioSrc = existingAudio.querySelector('source')?.src || existingAudio.src || '';
                const expectedPath = `/uploads/${question.audio_path}`;
                if (audioSrc.includes(question.audio_path) || audioSrc.endsWith(expectedPath)) {
                    currentTime = existingAudio.currentTime || audioState.currentTime;
                    wasPlaying = !existingAudio.paused || audioState.wasPlaying;
                    audioState.currentTime = currentTime;
                    audioState.wasPlaying = wasPlaying;
                }
            } else {
                currentTime = audioState.currentTime;
                wasPlaying = audioState.wasPlaying;
            }
        } else {
            audioState = { currentTime: 0, wasPlaying: false };
        }

        lastQuestionId = question.id;

        let imageHtml = '';
        let audioHtml = '';
        let mcHtml = '';

        if (question.image_path) {
            imageHtml = `<div class="question-media"><img src="/uploads/${escapeHtml(question.image_path)}" alt="Question Image" style="max-width: 100%; max-height: 300px; margin: 10px 0;"></div>`;
        }

        if (question.audio_path) {
            audioHtml = `<div class="question-media"><audio id="currentQuestionAudio" controls style="width: 100%; margin: 10px 0;"><source src="/uploads/${escapeHtml(question.audio_path)}" type="audio/mpeg">Your browser does not support the audio element.</audio></div>`;
        }

        if (question.question_type === 'multiple_choice' && question.options_list) {
            const labels = ['A', 'B', 'C', 'D', 'E', 'F'];
            mcHtml = '<div class="mc-options-preview" style="margin: 10px 0;">';
            question.options_list.forEach((opt, idx) => {
                const isCorrect = (question.correct_option_index === idx);
                mcHtml += `<div style="font-weight: ${isCorrect ? 'bold' : 'normal'}">${labels[idx]}. ${escapeHtml(opt)}${isCorrect ? ' (correct)' : ''}</div>`;
            });
            mcHtml += '</div>';
        }

        currentQuestionDisplay.innerHTML = `
            <div class="current-question">
                <div class="question-header">
                    <span class="category">${escapeHtml(question.category)}</span>
                    <span class="value">$${escapeHtml(question.value)}</span>
                </div>
                <div class="question-text">${escapeHtml(question.question_text)}</div>
                ${mcHtml}
                ${imageHtml}
                ${audioHtml}
                ${answerHtml}
            </div>
        `;

        if (audioHtml && isSameQuestion && (currentTime > 0 || audioState.currentTime > 0)) {
            const audio = currentQuestionDisplay.querySelector('#currentQuestionAudio');
            if (audio) {
                const timeToRestore = currentTime || audioState.currentTime;
                const shouldPlay = wasPlaying || audioState.wasPlaying;

                audio.addEventListener('loadedmetadata', () => {
                    audio.currentTime = timeToRestore;
                    if (shouldPlay) {
                        audio.play().catch(() => {});
                    }
                }, { once: true });

                if (audio.readyState >= 1) {
                    audio.currentTime = timeToRestore;
                    if (shouldPlay) {
                        audio.play().catch(() => {});
                    }
                }
            }
        }

        document.querySelectorAll('.question-card').forEach(card => {
            if (card.dataset.questionId == question.id) {
                card.style.border = '3px solid #ffc107';
                card.style.boxShadow = '0 0 10px rgba(255, 193, 7, 0.5)';
            } else {
                card.style.border = '';
                card.style.boxShadow = '';
            }
        });
    } else {
        currentQuestionDisplay.innerHTML = '<p>No question active. Click a question card to start.</p>';
        document.querySelectorAll('.question-card').forEach(card => {
            card.style.border = '';
            card.style.boxShadow = '';
        });
    }

    const currentBuzzerPlayer = state.current_buzzer_player || state.buzzer_player || null;
    const playersList = document.getElementById('playersList');
    const playersSection = document.querySelector('.players-section');

    if (state.game && state.game.is_ended) {
        if (playersSection) playersSection.style.display = 'none';
        playersList.innerHTML = '';
    } else {
        if (playersSection) {
            if (state.players && state.players.length > 0) {
                playersSection.style.display = 'block';
                const playersHeader = playersSection.querySelector('h2');
                if (playersHeader) {
                    playersHeader.textContent = 'Players';
                }
            } else {
                playersSection.style.display = 'none';
            }
        }
        playersList.innerHTML = '';
        if (state.players) {
            state.players.forEach(player => {
                const playerItem = document.createElement('div');
                playerItem.className = 'player-item';
                playerItem.dataset.playerId = player.id;
                if (currentBuzzerPlayer && currentBuzzerPlayer.id === player.id) {
                    playerItem.classList.add('active');
                }

                const connDot = player.is_connected ? '<span style="color: #28a745; margin-right: 5px;">●</span>' : '<span style="color: #6c757d; margin-right: 5px;">○</span>';

                playerItem.innerHTML = `
                    <div style="display: flex; align-items: center; justify-content: space-between; width: 100%;">
                        <div>
                            ${connDot}
                            <span class="player-name">${escapeHtml(player.name)}</span>
                        </div>
                        <div style="display: flex; align-items: center; gap: 10px;">
                            <span class="player-score">Score: $${escapeHtml(player.score)}</span>
                            <button class="btn btn-sm btn-danger kick-btn" style="padding: 2px 6px; font-size: 0.8rem;">Kick</button>
                        </div>
                    </div>
                `;

                playerItem.querySelector('.kick-btn').addEventListener('click', (e) => {
                    e.stopPropagation();
                    kickPlayer(player.id, player.name);
                });

                playersList.appendChild(playerItem);
            });
        }
    }

    const buzzerStatus = document.getElementById('buzzerStatus');
    const answerSection = document.getElementById('answerSection');
    const submittedAnswerDiv = document.getElementById('submittedAnswer');

    const markCorrectBtn = document.getElementById('markCorrectBtn');
    const markWrongBtn = document.getElementById('markWrongBtn');
    const skipPlayerBtn = document.getElementById('skipPlayerBtn');
    const closeQuestionBtn = document.getElementById('closeQuestionBtn');

    if (closeQuestionBtn) {
        closeQuestionBtn.disabled = !state.current_question;
    }
    if (skipPlayerBtn) {
        skipPlayerBtn.disabled = !currentBuzzerPlayer;
    }
    if (markWrongBtn) {
        markWrongBtn.disabled = !currentBuzzerPlayer;
    }
    if (markCorrectBtn) {
        const canMarkCorrect = !!currentBuzzerPlayer || (state.latest_answer && !state.latest_answer.is_correct);
        markCorrectBtn.disabled = !canMarkCorrect;
    }

    if (state.current_question && state.latest_answer) {
        const answerKey = `${state.latest_answer.player_id}_${state.latest_answer.answer_text}_${state.latest_answer.is_correct}_${state.latest_answer.points_delta}`;
        if (answerKey !== lastAnswerKey) {
            lastAnswerKey = answerKey;
            showAnswerResultPopup({
                is_correct: state.latest_answer.is_correct,
                player_name: state.latest_answer.player_name || (currentBuzzerPlayer ? currentBuzzerPlayer.name : 'Player'),
                answer_text: state.latest_answer.answer_text,
                question_value: state.current_question.value,
                points_delta: state.latest_answer.points_delta || 0
            });
        }
    }

    if (state.current_question) {
        if (currentBuzzerPlayer) {
            let deadlineText = '';
            if (state.answer_remaining_ms !== null && state.answer_remaining_ms !== undefined) {
                deadlineText = ` — Time: ${(state.answer_remaining_ms / 1000).toFixed(1)}s`;
            }
            buzzerStatus.innerHTML = `<p>${escapeHtml(currentBuzzerPlayer.name)} buzzed in!${deadlineText}</p>`;
            buzzerStatus.className = 'buzzer-status active';
            answerSection.style.display = 'block';
            document.getElementById('currentAnswerer').textContent = currentBuzzerPlayer.name;

            if (state.latest_answer) {
                const isCorrect = state.latest_answer.is_correct;
                const statusClass = isCorrect ? 'correct' : 'incorrect';
                const statusText = isCorrect ? '✓ Correct' : '✗ Incorrect';
                submittedAnswerDiv.innerHTML = `
                    <div class="answer-status ${statusClass}">${statusText}</div>
                    <div><strong>Answer:</strong> ${escapeHtml(state.latest_answer.answer_text)}</div>
                `;
                submittedAnswerDiv.style.display = 'block';
            } else {
                submittedAnswerDiv.innerHTML = '<em>Waiting for answer...</em>';
                submittedAnswerDiv.style.display = 'block';
            }
        } else {
            answerSection.style.display = 'none';
            if (state.countdown_remaining_ms > 0) {
                buzzerStatus.innerHTML = `<p>Countdown: ${(state.countdown_remaining_ms / 1000).toFixed(1)}s</p>`;
                buzzerStatus.className = 'buzzer-status';
            } else if (state.game && state.game.buzzer_active) {
                buzzerStatus.innerHTML = `<p>Buzzer active: ${(state.window_remaining_ms / 1000).toFixed(1)}s remaining</p>`;
                buzzerStatus.className = 'buzzer-status active';
            } else if (state.buzzer_expired) {
                buzzerStatus.innerHTML = `<p>Buzzer closed. Reopening in ${(state.reopen_remaining_ms / 1000).toFixed(1)}s.</p>`;
                buzzerStatus.className = 'buzzer-status';
            } else {
                buzzerStatus.innerHTML = '<p>Waiting for buzzes...</p>';
                buzzerStatus.className = 'buzzer-status';
            }
        }

        const buzzResultsList = document.getElementById('buzzResultsList');
        const buzzResultsSection = document.getElementById('buzzResultsSection');
        if (state.buzz_results && state.buzz_results.length > 0) {
            buzzResultsSection.style.display = 'block';
            buzzResultsList.innerHTML = '';
            state.buzz_results.forEach(res => {
                const item = document.createElement('div');
                item.className = 'buzz-result-item';
                let offsetStr = '';
                if (res.offset_ms !== null && res.offset_ms !== undefined) {
                    offsetStr = ` (+${(res.offset_ms / 1000).toFixed(2)}s)`;
                }
                item.innerHTML = `
                    <span><strong>${escapeHtml(res.player_name)}</strong>${offsetStr}</span>
                    <span class="status-badge status-${escapeHtml(res.status)}">${escapeHtml(res.status)}</span>
                `;
                buzzResultsList.appendChild(item);
            });
        } else {
            buzzResultsSection.style.display = 'none';
        }

        const answerHistory = document.getElementById('answerHistory');
        const answerHistoryList = document.getElementById('answerHistoryList');
        if (state.answer_history && state.answer_history.length > 0) {
            answerHistory.style.display = 'block';
            answerHistoryList.innerHTML = '';
            state.answer_history.forEach(answer => {
                const isCorrect = answer.is_correct;
                const statusClass = isCorrect ? 'correct' : 'incorrect';
                const statusText = isCorrect ? `✓ +$${answer.points_delta || 0}` : '✗ 0 pts';
                const item = document.createElement('div');
                item.className = `answer-history-item ${statusClass}`;
                item.innerHTML = `
                    <div class="answer-history-player">${escapeHtml(answer.player_name)}</div>
                    <div class="answer-history-answer">${escapeHtml(answer.answer_text)}</div>
                    <div class="answer-history-status ${statusClass}">${statusText}</div>
                `;
                answerHistoryList.appendChild(item);
            });
        } else {
            answerHistory.style.display = 'none';
        }
    } else {
        buzzerStatus.innerHTML = '<p>Waiting for question...</p>';
        buzzerStatus.className = 'buzzer-status';
        answerSection.style.display = 'none';
        document.getElementById('buzzResultsSection').style.display = 'none';
        document.getElementById('answerHistory').style.display = 'none';
    }

    const finalStandingsPanel = document.getElementById('finalStandingsPanel');
    if (state.game_finished) {
        finalStandingsPanel.style.display = 'block';
        const standingsList = document.getElementById('finalStandingsList');
        standingsList.innerHTML = '';
        if (state.standings) {
            state.standings.forEach((player, idx) => {
                const rankText = idx === 0 ? '🏆 Winner' : `#${idx + 1}`;
                const div = document.createElement('div');
                div.className = 'standing-row' + (idx === 0 ? ' winner-row' : '');
                div.innerHTML = `
                    <span><strong>${rankText}:</strong> ${escapeHtml(player.name)}</span>
                    <span><strong>$${escapeHtml(player.score)}</strong></span>
                `;
                standingsList.appendChild(div);
            });
        }
    } else {
        finalStandingsPanel.style.display = 'none';
    }
}

function showAnswerResultPopup(data) {
    const modal = document.getElementById('answerResultModal');
    const content = document.getElementById('answerResultContent');

    const isCorrect = data.is_correct;
    const statusClass = isCorrect ? 'correct' : 'incorrect';
    const statusText = isCorrect ? '✓ CORRECT!' : '✗ INCORRECT';
    const pointsStr = isCorrect ? `+$${data.question_value}` : '0 pts (Wrong answers don\'t deduct points)';
    const message = isCorrect
        ? `${escapeHtml(data.player_name)} answered correctly!<br>Answer: "${escapeHtml(data.answer_text)}"<br>Points awarded: <strong>${pointsStr}</strong>`
        : `${escapeHtml(data.player_name)} answered incorrectly.<br>Answer: "${escapeHtml(data.answer_text)}"<br>${pointsStr}`;

    content.innerHTML = `
        <div class="answer-result-popup ${statusClass}">
            <h2>${statusText}</h2>
            <div class="answer-result-message">${message}</div>
            <button class="btn btn-primary" id="closePopupBtn">OK</button>
        </div>
    `;

    modal.style.display = 'block';

    document.getElementById('closePopupBtn').addEventListener('click', () => {
        modal.style.display = 'none';
    });
}

window.addEventListener('beforeunload', () => {
    if (pollInterval) {
        clearInterval(pollInterval);
    }
});
