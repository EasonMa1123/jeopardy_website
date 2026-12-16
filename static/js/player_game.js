let pollInterval = null;
let isPolling = false;
let canBuzz = false;
let isCurrentBuzzer = false;
let lastRenderKey = null;
let lastSeenAnswerKey = null;
let audioState = { currentTime: 0, wasPlaying: false };
let lastQuestionId = null;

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
    const buzzerBtn = document.getElementById('buzzerBtn');
    const buzzerStatus = document.getElementById('buzzerStatus');
    const submitAnswerBtn = document.getElementById('submitAnswerBtn');
    const answerInput = document.getElementById('answerInput');
    const mcOptionsList = document.getElementById('mcOptionsList');

    if (buzzerBtn) {
        buzzerBtn.addEventListener('click', async () => {
            if (!canBuzz) return;
            canBuzz = false;
            buzzerBtn.disabled = true;
            buzzerBtn.textContent = 'Sending buzz…';
            buzzerBtn.style.backgroundColor = '#007bff';

            try {
                const response = await fetch('/player/buzz', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({})
                });

                const data = await response.json();
                if (data.result === 'accepted' || data.result === 'already_buzzed') {
                    buzzerBtn.textContent = 'BUZZ RECORDED';
                    buzzerBtn.style.backgroundColor = '#007bff';
                    buzzerStatus.textContent = data.message || 'Buzz recorded — comparing press times.';
                } else {
                    buzzerStatus.textContent = data.message || 'Could not buzz in';
                }
            } catch (error) {
                console.error('Buzz error:', error);
                buzzerStatus.textContent = 'Error buzzing in';
            }
        });
    }

    if (submitAnswerBtn) {
        submitAnswerBtn.addEventListener('click', async () => {
            if (!answerInput) return;
            const answer = answerInput.value.trim();
            if (!answer) {
                alert('Please enter an answer');
                return;
            }
            await submitAnswer(answer, submitAnswerBtn);
        });
    }

    if (answerInput) {
        answerInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                if (submitAnswerBtn) submitAnswerBtn.click();
            }
        });
    }

    if (mcOptionsList) {
        mcOptionsList.addEventListener('click', async (e) => {
            const btn = e.target.closest('button.mc-option-btn');
            if (!btn || btn.disabled) return;
            const optionVal = btn.dataset.option;
            if (!optionVal) return;

            const allBtns = mcOptionsList.querySelectorAll('button.mc-option-btn');
            allBtns.forEach(b => { b.disabled = true; });
            btn.textContent = 'Submitting…';

            const success = await submitAnswer(optionVal, null);
            if (!success) {
                allBtns.forEach(b => {
                    b.disabled = false;
                    b.innerHTML = `<span class="mc-label" style="font-weight: bold; margin-right: 8px;">${escapeHtml(b.dataset.label)}.</span> ${escapeHtml(b.dataset.option)}`;
                });
            }
        });
    }
}

async function submitAnswer(answerText, btnElement) {
    if (btnElement) {
        btnElement.disabled = true;
        btnElement.textContent = 'Submitting…';
    }

    try {
        const response = await fetch('/player/submit_answer', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ answer_text: answerText })
        });

        const data = await response.json();

        if (data.success) {
            const answerInput = document.getElementById('answerInput');
            if (answerInput) answerInput.value = '';
            return true;
        } else {
            alert(data.message || data.error || 'Could not submit answer');
            if (btnElement) {
                btnElement.disabled = false;
                btnElement.textContent = 'Submit Answer';
            }
            return false;
        }
    } catch (error) {
        console.error('Error submitting answer:', error);
        alert('Error submitting answer');
        if (btnElement) {
            btnElement.disabled = false;
            btnElement.textContent = 'Submit Answer';
        }
        return false;
    }
}

function startPolling() {
    pollGameState();
    pollInterval = setInterval(pollGameState, 500);
}

async function pollGameState() {
    if (isPolling) return;
    isPolling = true;

    try {
        const response = await fetch(`/player/game_state/${encodeURIComponent(roomCode)}`);

        if (response.status === 401 || response.status === 404) {
            sessionStorage.setItem('jeopardy_join_message', 'Game restarted or you were removed — rejoin with the room code');
            window.location.href = '/player/join';
            return;
        }

        const data = await response.json();

        if (data.error) {
            if (data.game_ended || data.error === 'Player not found') {
                sessionStorage.setItem('jeopardy_join_message', data.error || 'Game ended');
                window.location.href = '/player/join';
                return;
            }
            console.error('Game state error:', data.error);
            return;
        }

        updateGameState(data);
    } catch (error) {
        console.error('Polling error:', error);
    } finally {
        isPolling = false;
    }
}

function updateGameState(state) {
    updateLeaderboard(state);
    updateFeedbackBanner(state);

    if (state.game_finished) {
        renderGameFinished(state);
        return;
    }

    const currentQuestionDisplay = document.getElementById('currentQuestionDisplay');
    const buzzerSection = document.getElementById('buzzerSection');
    const answerSection = document.getElementById('answerSection');

    if (state.current_question) {
        const q = state.current_question;
        const currentRenderKey = `${q.id}_${state.is_current_buzzer}_${q.question_type}`;

        if (lastRenderKey !== currentRenderKey) {
            lastRenderKey = currentRenderKey;
            renderQuestionContent(q, state);
        } else {
            updateAudioTime(q);
        }

        if (state.is_current_buzzer) {
            buzzerSection.style.display = 'none';
            answerSection.style.display = 'block';
            isCurrentBuzzer = true;
            canBuzz = false;
            updateAnswerTimer(state);
        } else {
            isCurrentBuzzer = false;
            answerSection.style.display = 'none';
            buzzerSection.style.display = 'block';
            updateBuzzerControls(state);
        }
    } else {
        lastRenderKey = 'no_question';
        renderWaitingState(state);
        buzzerSection.style.display = 'none';
        answerSection.style.display = 'none';
        canBuzz = false;
        isCurrentBuzzer = false;
    }

    if (state.player) {
        const scoreElem = document.getElementById('playerScore');
        if (scoreElem) scoreElem.textContent = '$' + state.player.score;
    }
}

function updateAudioTime(question) {
    if (question.audio_path) {
        const audio = document.querySelector('#currentQuestionDisplay audio');
        if (audio) {
            audioState.currentTime = audio.currentTime;
            audioState.wasPlaying = !audio.paused;
        }
    }
}

function renderQuestionContent(q, state) {
    const currentQuestionDisplay = document.getElementById('currentQuestionDisplay');
    
    const isSameQuestion = (lastQuestionId === q.id);
    let currentTime = 0;
    let wasPlaying = false;
    if (isSameQuestion && q.audio_path) {
        currentTime = audioState.currentTime;
        wasPlaying = audioState.wasPlaying;
    } else {
        audioState = { currentTime: 0, wasPlaying: false };
    }
    lastQuestionId = q.id;

    let imageHtml = '';
    let audioHtml = '';

    if (q.image_path) {
        imageHtml = `<div class="question-media"><img src="/uploads/${escapeHtml(q.image_path)}" alt="Question Image" style="max-width: 100%; max-height: 300px; margin: 10px 0;"></div>`;
    }

    if (q.audio_path) {
        audioHtml = `<div class="question-media"><audio id="currentQuestionAudio" controls style="width: 100%; margin: 10px 0;"><source src="/uploads/${escapeHtml(q.audio_path)}" type="audio/mpeg">Your browser does not support audio.</audio></div>`;
    }

    currentQuestionDisplay.innerHTML = `
        <div class="current-question">
            <div class="question-header">
                <span class="category">${escapeHtml(q.category)}</span>
                <span class="value">$${q.value}</span>
            </div>
            <div class="question-text">${escapeHtml(q.question_text)}</div>
            ${imageHtml}
            ${audioHtml}
        </div>
    `;

    if (q.audio_path && isSameQuestion && currentTime > 0) {
        const audio = currentQuestionDisplay.querySelector('#currentQuestionAudio');
        if (audio) {
            audio.addEventListener('loadedmetadata', () => {
                audio.currentTime = currentTime;
                if (wasPlaying) audio.play().catch(() => {});
            }, { once: true });
            if (audio.readyState >= 1) {
                audio.currentTime = currentTime;
                if (wasPlaying) audio.play().catch(() => {});
            }
        }
    }

    const typeAnswerInput = document.getElementById('typeAnswerInput');
    const mcAnswerInput = document.getElementById('mcAnswerInput');
    const mcOptionsList = document.getElementById('mcOptionsList');

    if (state.is_current_buzzer) {
        if (q.question_type === 'multiple_choice' && q.options_list && q.options_list.length > 0) {
            typeAnswerInput.style.display = 'none';
            mcAnswerInput.style.display = 'block';
            mcOptionsList.innerHTML = '';
            const labels = ['A', 'B', 'C', 'D', 'E', 'F'];
            q.options_list.forEach((option, index) => {
                const label = labels[index] || String(index + 1);
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'mc-option-btn';
                btn.style.cssText = 'display: block; width: 100%; margin: 8px 0; padding: 12px; font-size: 1rem; text-align: left; background: #f8f9fa; border: 2px solid #0d6efd; border-radius: 6px; cursor: pointer; color: #212529;';
                btn.dataset.option = option;
                btn.dataset.label = label;
                btn.innerHTML = `<span class="mc-label" style="font-weight: bold; margin-right: 8px;">${escapeHtml(label)}.</span> ${escapeHtml(option)}`;
                mcOptionsList.appendChild(btn);
            });
        } else {
            typeAnswerInput.style.display = 'block';
            mcAnswerInput.style.display = 'none';
            const answerInput = document.getElementById('answerInput');
            if (answerInput) answerInput.value = '';
        }
    }
}

function updateAnswerTimer(state) {
    const answerTitle = document.querySelector('#answerSection h3');
    if (answerTitle) {
        if (state.answer_remaining_ms !== null && state.answer_remaining_ms !== undefined) {
            const sec = Math.max(0, Math.ceil(state.answer_remaining_ms / 1000));
            answerTitle.textContent = `Your Turn to Answer! (${sec}s remaining)`;
        } else {
            answerTitle.textContent = 'Your Turn to Answer!';
        }
    }
}

function updateBuzzerControls(state) {
    const buzzerBtn = document.getElementById('buzzerBtn');
    const buzzerStatus = document.getElementById('buzzerStatus');
    if (!buzzerBtn || !buzzerStatus) return;

    let ownBuzzResult = null;
    if (state.buzz_results && state.player) {
        ownBuzzResult = state.buzz_results.find(r => r.player_id === state.player.id);
    }

    let marginText = '';
    if (ownBuzzResult && ownBuzzResult.margin_ms !== null && ownBuzzResult.margin_ms > 0) {
        const secDiff = (ownBuzzResult.margin_ms / 1000).toFixed(2);
        marginText = ` — ${secDiff}s behind`;
    }

    if (state.current_buzzer_player) {
        const sec = state.answer_remaining_ms ? ` (${Math.ceil(state.answer_remaining_ms / 1000)}s left)` : '';
        buzzerBtn.disabled = true;
        buzzerBtn.textContent = 'WAITING…';
        buzzerBtn.style.backgroundColor = '#343a40';
        buzzerBtn.style.color = '#ffffff';
        buzzerStatus.textContent = `${escapeHtml(state.current_buzzer_player.name)} is answering…${sec}`;
        canBuzz = false;
    } else if ((state.lockout_remaining_ms !== null && state.lockout_remaining_ms > 0) || (state.can_buzz === false && !state.buzz_status)) {
        const sec = state.lockout_remaining_ms ? Math.ceil(state.lockout_remaining_ms / 1000) : 0;
        buzzerBtn.disabled = true;
        buzzerBtn.textContent = sec > 0 ? `LOCKED OUT — ${sec}s` : 'LOCKED OUT';
        buzzerBtn.style.backgroundColor = '#f57c00';
        buzzerBtn.style.color = '#ffffff';
        buzzerStatus.textContent = 'LOCKED OUT — Incorrect answer or attempted buzz while locked out.';
        canBuzz = false;
    } else if (state.buzz_status === 'pending') {
        buzzerBtn.disabled = true;
        buzzerBtn.textContent = 'BUZZ RECORDED';
        buzzerBtn.style.backgroundColor = '#007bff';
        buzzerBtn.style.color = '#ffffff';
        buzzerStatus.textContent = 'Buzz recorded — processing press times…' + marginText;
        canBuzz = false;
    } else if (state.buzz_status === 'queued') {
        buzzerBtn.disabled = true;
        buzzerBtn.textContent = 'QUEUED';
        buzzerBtn.style.backgroundColor = '#007bff';
        buzzerBtn.style.color = '#ffffff';
        buzzerStatus.textContent = 'You are in queue' + marginText + '.';
        canBuzz = false;
    } else if (state.countdown_remaining_ms > 0) {
        const sec = (state.countdown_remaining_ms / 1000).toFixed(1);
        buzzerBtn.disabled = true;
        buzzerBtn.textContent = `WAIT — opens in ${sec}s`;
        buzzerBtn.style.backgroundColor = '#6c757d';
        buzzerBtn.style.color = '#ffffff';
        buzzerStatus.textContent = `Buzzer opens in ${sec}s`;
        canBuzz = false;
    } else if (state.can_buzz) {
        buzzerBtn.disabled = false;
        buzzerBtn.textContent = 'BUZZ IN';
        buzzerBtn.style.backgroundColor = '#28a745';
        buzzerBtn.style.color = '#ffffff';
        const sec = state.window_remaining_ms ? (state.window_remaining_ms / 1000).toFixed(1) : '0.0';
        buzzerStatus.textContent = `Buzzer OPEN — ${sec}s remaining!`;
        canBuzz = true;
    } else if (state.buzzer_expired || (state.reopen_remaining_ms !== null && state.reopen_remaining_ms > 0)) {
        const sec = state.reopen_remaining_ms ? (state.reopen_remaining_ms / 1000).toFixed(1) : '0.0';
        buzzerBtn.disabled = true;
        buzzerBtn.textContent = 'BUZZER CLOSED';
        buzzerBtn.style.backgroundColor = '#6c757d';
        buzzerBtn.style.color = '#ffffff';
        buzzerStatus.textContent = `Next window opens in ${sec}s`;
        canBuzz = false;
    } else {
        buzzerBtn.disabled = true;
        buzzerBtn.textContent = 'BUZZER CLOSED';
        buzzerBtn.style.backgroundColor = '#6c757d';
        buzzerBtn.style.color = '#ffffff';
        buzzerStatus.textContent = 'Waiting for next buzzer window.';
        canBuzz = false;
    }
}

function renderWaitingState(state) {
    const currentQuestionDisplay = document.getElementById('currentQuestionDisplay');
    let lastPlayerHtml = '';
    if (state.last_correct_player) {
        lastPlayerHtml = `<div class="last-correct-player" style="margin-top: 15px; padding: 15px; background: #d4edda; border-radius: 5px; color: #155724; border: 2px solid #28a745;">
            <strong>Last correct answer:</strong> ${escapeHtml(state.last_correct_player.name)} (Score: $${state.last_correct_player.score})
        </div>`;
    }
    currentQuestionDisplay.innerHTML = `
        <div class="waiting-box" style="text-align: center; padding: 20px;">
            <h3>Waiting for host to start a question…</h3>
            <p class="how-to-line" style="color: #6c757d; font-style: italic; margin-top: 10px;">
                Buzz when the button turns green. Wrong answers don't deduct points.
            </p>
            ${lastPlayerHtml}
        </div>
    `;
}

function updateFeedbackBanner(state) {
    const banner = document.getElementById('feedbackBanner');
    if (!banner) return;

    if (!state.latest_answer) {
        banner.style.display = 'none';
        return;
    }

    const ans = state.latest_answer;
    const answerKey = `${ans.player_id}_${ans.question_id || ''}_${ans.answer_text}_${ans.is_correct}_${ans.points_delta}`;

    if (lastSeenAnswerKey !== answerKey) {
        lastSeenAnswerKey = answerKey;
        banner.style.display = 'block';
        banner.style.padding = '12px 16px';
        banner.style.marginBottom = '15px';
        banner.style.borderRadius = '6px';
        banner.style.fontWeight = 'bold';
        banner.style.textAlign = 'center';

        if (ans.is_correct) {
            banner.style.backgroundColor = '#d4edda';
            banner.style.color = '#155724';
            banner.style.border = '2px solid #28a745';
            banner.innerHTML = `${escapeHtml(ans.player_name)} answered "${escapeHtml(ans.answer_text)}" — correct! +$${ans.points_delta}`;
        } else {
            banner.style.backgroundColor = '#f8d7da';
            banner.style.color = '#721c24';
            banner.style.border = '2px solid #f5c6cb';
            banner.innerHTML = `${escapeHtml(ans.player_name)} answered "${escapeHtml(ans.answer_text)}" — incorrect (no points deducted)`;
        }
    }
}

function updateLeaderboard(state) {
    const leaderboardList = document.getElementById('leaderboardList');
    if (!leaderboardList) return;
    leaderboardList.innerHTML = '';

    const playersList = state.standings || state.players || [];
    playersList.forEach(p => {
        const item = document.createElement('div');
        item.className = 'leaderboard-item';
        if (state.player && p.id === state.player.id) {
            item.classList.add('current-player');
        }

        const connStatus = p.is_connected !== false ? '' : ' <small style="color: #6c757d;">(offline)</small>';

        item.innerHTML = `
            <span>${escapeHtml(p.name)}${connStatus}</span>
            <span>$${p.score}</span>
        `;
        leaderboardList.appendChild(item);
    });
}

function renderGameFinished(state) {
    const currentQuestionDisplay = document.getElementById('currentQuestionDisplay');
    const buzzerSection = document.getElementById('buzzerSection');
    const answerSection = document.getElementById('answerSection');

    buzzerSection.style.display = 'none';
    answerSection.style.display = 'none';

    const standings = state.standings || state.players || [];
    const winner = standings.length > 0 ? standings[0] : null;
    const winnerName = winner ? escapeHtml(winner.name) : 'None';

    let standingsRowsHtml = standings.map((p, idx) => {
        const isWinner = idx === 0 && p.score > 0;
        const rowStyle = isWinner ? 'font-weight: bold; background: #fff3cd;' : '';
        return `<tr style="${rowStyle}">
            <td style="padding: 8px; border: 1px solid #dee2e6;">${idx + 1}</td>
            <td style="padding: 8px; border: 1px solid #dee2e6;">${escapeHtml(p.name)} ${isWinner ? '👑' : ''}</td>
            <td style="padding: 8px; border: 1px solid #dee2e6;">$${p.score}</td>
        </tr>`;
    }).join('');

    currentQuestionDisplay.innerHTML = `
        <div class="game-finished-container" style="text-align: center; padding: 20px;">
            <h2 style="color: #28a745; margin-bottom: 10px;">Game Over — winner: ${winnerName}</h2>
            <h4 style="margin-top: 20px;">Final Standings</h4>
            <table style="width: 100%; max-width: 400px; margin: 0 auto; border-collapse: collapse; text-align: left;">
                <thead>
                    <tr style="background: #e9ecef;">
                        <th style="padding: 8px; border: 1px solid #dee2e6;">Rank</th>
                        <th style="padding: 8px; border: 1px solid #dee2e6;">Player</th>
                        <th style="padding: 8px; border: 1px solid #dee2e6;">Score</th>
                    </tr>
                </thead>
                <tbody>
                    ${standingsRowsHtml}
                </tbody>
            </table>
        </div>
    `;
}

window.addEventListener('beforeunload', () => {
    if (pollInterval) {
        clearInterval(pollInterval);
    }
});
