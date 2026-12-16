document.addEventListener('DOMContentLoaded', function() {
    const createGameBtn = document.getElementById('createGameBtn');
    
    function escapeHtml(str) {
        if (!str) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }
    
    // Inject modal HTML into DOM if not present
    if (!document.getElementById('createGameModal')) {
        const modalHtml = `
            <div id="createGameModal" class="modal" style="display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.5); align-items: center; justify-content: center;">
                <div class="modal-content" style="background: white; padding: 20px; border-radius: 5px; width: 100%; max-width: 400px;">
                    <h3>Create New Game</h3>
                    <div id="createGameError" style="color: red; margin-bottom: 10px; display: none;"></div>
                    <form id="createGameForm">
                        <div style="margin-bottom: 10px;">
                            <label for="modalGameName">Game Name (optional):</label>
                            <input type="text" id="modalGameName" style="width: 100%; padding: 8px; margin-top: 5px;" maxlength="100">
                        </div>
                        <div style="margin-bottom: 15px;">
                            <label for="modalGameDescription">Game Description (optional):</label>
                            <textarea id="modalGameDescription" style="width: 100%; padding: 8px; margin-top: 5px;" rows="3" maxlength="500"></textarea>
                        </div>
                        <div style="display: flex; justify-content: flex-end; gap: 10px;">
                            <button type="button" id="cancelCreateGame" class="btn btn-secondary">Cancel</button>
                            <button type="submit" class="btn btn-primary">Create</button>
                        </div>
                    </form>
                </div>
            </div>
        `;
        document.body.insertAdjacentHTML('beforeend', modalHtml);
    }

    const modal = document.getElementById('createGameModal');
    const cancelBtn = document.getElementById('cancelCreateGame');
    const form = document.getElementById('createGameForm');
    const errorDiv = document.getElementById('createGameError');
    const nameInput = document.getElementById('modalGameName');
    const descInput = document.getElementById('modalGameDescription');

    createGameBtn.addEventListener('click', function() {
        errorDiv.style.display = 'none';
        errorDiv.textContent = '';
        nameInput.value = '';
        descInput.value = '';
        modal.style.display = 'flex';
        nameInput.focus();
    });

    cancelBtn.addEventListener('click', function() {
        modal.style.display = 'none';
    });

    modal.addEventListener('click', function(e) {
        if (e.target === modal) {
            modal.style.display = 'none';
        }
    });

    form.addEventListener('submit', async function(e) {
        e.preventDefault();
        const gameName = nameInput.value.trim();
        const gameDescription = descInput.value.trim();

        errorDiv.style.display = 'none';
        errorDiv.textContent = '';

        try {
            const response = await fetch('/host/create_game', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    game_name: gameName,
                    game_description: gameDescription
                })
            });
            
            const data = await response.json();
            
            if (data.success) {
                window.location.reload();
            } else {
                errorDiv.textContent = data.error || 'Error creating game';
                errorDiv.style.display = 'block';
            }
        } catch (error) {
            console.error('Error:', error);
            errorDiv.textContent = 'Error creating game';
            errorDiv.style.display = 'block';
        }
    });
    
    // Delete game buttons
    document.querySelectorAll('.delete-game-btn').forEach(btn => {
        btn.addEventListener('click', async function() {
            const gameId = this.dataset.gameId;
            if (confirm('Are you sure you want to delete this game? This cannot be undone.')) {
                try {
                    const response = await fetch(`/host/delete_game/${gameId}`, {
                        method: 'POST'
                    });
                    const data = await response.json();
                    if (data.success) {
                        window.location.reload();
                    } else {
                        alert('Error deleting game: ' + (data.error || 'Unknown error'));
                    }
                } catch (error) {
                    console.error('Error:', error);
                    alert('Error deleting game');
                }
            }
        });
    });
});
