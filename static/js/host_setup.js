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
    setupExportImport();
    setupValidationAndStart();
});

function setupValidationAndStart() {
    const startBtn = document.getElementById('startGameBtn');
    const questionCards = document.querySelectorAll('.question-card');
    if (startBtn && questionCards.length === 0) {
        startBtn.classList.add('disabled');
        startBtn.setAttribute('disabled', 'disabled');
        startBtn.setAttribute('title', 'Add at least one question to start the game.');
        startBtn.addEventListener('click', function(e) {
            e.preventDefault();
        });
    }
}

function showModalError(message) {
    let errDiv = document.getElementById('modalErrorMessage');
    if (!errDiv) {
        const form = document.getElementById('addQuestionForm');
        errDiv = document.createElement('div');
        errDiv.id = 'modalErrorMessage';
        errDiv.style.color = '#ff6b6b';
        errDiv.style.marginBottom = '15px';
        errDiv.style.fontWeight = 'bold';
        form.insertBefore(errDiv, form.firstChild);
    }
    errDiv.textContent = message;
}

function clearModalError() {
    const errDiv = document.getElementById('modalErrorMessage');
    if (errDiv) {
        errDiv.textContent = '';
    }
}

function showToast(message, isError = false) {
    let toast = document.getElementById('setupToast');
    if (!toast) {
        toast = document.createElement('div');
        toast.id = 'setupToast';
        toast.style.position = 'fixed';
        toast.style.bottom = '20px';
        toast.style.right = '20px';
        toast.style.padding = '12px 20px';
        toast.style.borderRadius = '5px';
        toast.style.color = '#fff';
        toast.style.fontWeight = 'bold';
        toast.style.zIndex = '10000';
        toast.style.transition = 'opacity 0.3s ease';
        document.body.appendChild(toast);
    }
    toast.style.backgroundColor = isError ? '#e74c3c' : '#2ecc71';
    toast.textContent = message;
    toast.style.opacity = '1';
    setTimeout(() => {
        toast.style.opacity = '0';
    }, 3000);
}

function setupExportImport() {
    const exportBtn = document.getElementById('exportQuestionsBtn');
    const importBtn = document.getElementById('importQuestionsBtn');
    const importFile = document.getElementById('importQuestionsFile');
    
    if (exportBtn) {
        exportBtn.addEventListener('click', async function() {
            try {
                const response = await fetch(`/host/export_questions/${gameId}`);
                const data = await response.json();
                
                if (data.success) {
                    const jsonStr = JSON.stringify(data.questions, null, 2);
                    const blob = new Blob([jsonStr], { type: 'application/json' });
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement('a');
                    a.href = url;
                    a.download = `questions_${gameId}.json`;
                    document.body.appendChild(a);
                    a.click();
                    document.body.removeChild(a);
                    URL.revokeObjectURL(url);
                    showToast(`Exported ${data.questions.length} questions successfully!`);
                } else {
                    showToast('Error exporting questions: ' + (data.error || 'Unknown error'), true);
                }
            } catch (error) {
                console.error('Export error:', error);
                showToast('Error exporting questions: ' + error.message, true);
            }
        });
    }
    
    if (importBtn) {
        importBtn.addEventListener('click', function() {
            importFile.click();
        });
    }
    
    if (importFile) {
        importFile.addEventListener('change', async function(e) {
            const file = e.target.files[0];
            if (!file) return;
            
            try {
                const text = await file.text();
                const jsonData = JSON.parse(text);
                
                if (!Array.isArray(jsonData) && !Array.isArray(jsonData.questions)) {
                    showToast('Invalid format: JSON must contain an array or have "questions"', true);
                    return;
                }
                
                const questions = Array.isArray(jsonData) ? jsonData : jsonData.questions;
                
                if (!confirm(`Import ${questions.length} questions? This will add them to existing questions.`)) {
                    return;
                }
                
                const response = await fetch(`/host/import_questions/${gameId}`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    },
                    body: JSON.stringify({ questions: questions })
                });
                
                const data = await response.json();
                
                if (data.success) {
                    showToast(`Successfully imported ${data.imported_count || questions.length} questions!`);
                    setTimeout(() => location.reload(), 1000);
                } else {
                    showToast('Error importing questions: ' + (data.error || 'Unknown error'), true);
                }
            } catch (error) {
                console.error('Import error:', error);
                showToast('Error importing questions: ' + error.message, true);
            } finally {
                importFile.value = '';
            }
        });
    }
}

function setupEventListeners() {
    const addQuestionBtn = document.getElementById('addQuestionBtn');
    const modal = document.getElementById('addQuestionModal');
    const closeBtn = modal.querySelector('.close');
    const addQuestionForm = document.getElementById('addQuestionForm');
    const questionTypeSelect = document.getElementById('question_type');
    const mcOptionsSection = document.getElementById('mcOptionsSection');
    const typeAnswerSection = document.getElementById('typeAnswerSection');
    const alternateAnswersSection = document.getElementById('alternateAnswersSection');
    const answerInput = document.getElementById('answer');
    const mcOptionsInput = document.getElementById('mcOptions');
    const editQuestionIdInput = document.getElementById('editQuestionId');
    const modalTitle = document.getElementById('modalTitle');
    const submitBtn = document.getElementById('submitBtn');
    const cancelEditBtn = document.getElementById('cancelEditBtn');
    const imageFileInput = document.getElementById('image_file');
    const audioFileInput = document.getElementById('audio_file');
    const imagePreview = document.getElementById('imagePreview');
    const imagePreviewImg = document.getElementById('imagePreviewImg');
    const audioPreview = document.getElementById('audioPreview');
    const audioPreviewPlayer = document.getElementById('audioPreviewPlayer');
    const removeImageBtn = document.getElementById('removeImageBtn');
    const removeAudioBtn = document.getElementById('removeAudioBtn');
    let isEditMode = false;
    let currentImagePath = null;
    let currentAudioPath = null;
    
    questionTypeSelect.addEventListener('change', function() {
        if (this.value === 'multiple_choice') {
            mcOptionsSection.style.display = 'block';
            typeAnswerSection.style.display = 'none';
            if (alternateAnswersSection) alternateAnswersSection.style.display = 'none';
            answerInput.removeAttribute('required');
            mcOptionsInput.setAttribute('required', 'required');
        } else {
            mcOptionsSection.style.display = 'none';
            typeAnswerSection.style.display = 'block';
            if (alternateAnswersSection) alternateAnswersSection.style.display = 'block';
            mcOptionsInput.removeAttribute('required');
            answerInput.setAttribute('required', 'required');
        }
    });
    
    function resetToAddMode() {
        isEditMode = false;
        editQuestionIdInput.value = '';
        modalTitle.textContent = 'Add Question';
        submitBtn.textContent = 'Add Question';
        cancelEditBtn.style.display = 'none';
        addQuestionForm.reset();
        clearModalError();
        questionTypeSelect.dispatchEvent(new Event('change'));
        imagePreview.style.display = 'none';
        audioPreview.style.display = 'none';
        removeImageBtn.style.display = 'none';
        removeAudioBtn.style.display = 'none';
        currentImagePath = null;
        currentAudioPath = null;
    }
    
    imageFileInput.addEventListener('change', function(e) {
        const file = e.target.files[0];
        if (file) {
            const reader = new FileReader();
            reader.onload = function(e) {
                imagePreviewImg.src = e.target.result;
                imagePreview.style.display = 'block';
                removeImageBtn.style.display = 'inline-block';
            };
            reader.readAsDataURL(file);
        }
    });
    
    audioFileInput.addEventListener('change', function(e) {
        const file = e.target.files[0];
        if (file) {
            const url = URL.createObjectURL(file);
            audioPreviewPlayer.src = url;
            audioPreview.style.display = 'block';
            removeAudioBtn.style.display = 'inline-block';
        }
    });
    
    removeImageBtn.addEventListener('click', function() {
        imageFileInput.value = '';
        imagePreview.style.display = 'none';
        removeImageBtn.style.display = 'none';
        if (isEditMode && currentImagePath) {
            currentImagePath = null;
        }
    });
    
    removeAudioBtn.addEventListener('click', function() {
        audioFileInput.value = '';
        audioPreview.style.display = 'none';
        removeAudioBtn.style.display = 'none';
        audioPreviewPlayer.src = '';
        if (isEditMode && currentAudioPath) {
            currentAudioPath = null;
        }
    });
    
    addQuestionBtn.addEventListener('click', () => {
        resetToAddMode();
        modal.style.display = 'block';
    });
    
    closeBtn.addEventListener('click', () => {
        modal.style.display = 'none';
        resetToAddMode();
    });
    
    cancelEditBtn.addEventListener('click', () => {
        resetToAddMode();
        modal.style.display = 'none';
    });
    
    window.addEventListener('click', (e) => {
        if (e.target === modal) {
            modal.style.display = 'none';
            resetToAddMode();
        }
    });
    
    document.querySelectorAll('.question-card').forEach(card => {
        card.addEventListener('click', async function(e) {
            if (e.target.classList.contains('delete-question-btn')) {
                return;
            }
            const questionId = this.dataset.questionId;
            await loadQuestionForEdit(questionId);
        });
    });
    
    async function loadQuestionForEdit(questionId) {
        try {
            const response = await fetch(`/host/get_question/${questionId}`);
            const data = await response.json();
            
            if (data.success) {
                const question = data.question;
                isEditMode = true;
                editQuestionIdInput.value = questionId;
                modalTitle.textContent = 'Edit Question';
                submitBtn.textContent = 'Update Question';
                cancelEditBtn.style.display = 'inline-block';
                clearModalError();
                
                document.getElementById('category').value = question.category || '';
                document.getElementById('value').value = question.value || 100;
                document.getElementById('question_text').value = question.question_text || '';
                document.getElementById('question_type').value = question.question_type || 'type_answer';
                document.getElementById('alternate_answers').value = question.alternate_answers || '';
                
                questionTypeSelect.dispatchEvent(new Event('change'));
                
                if (question.question_type === 'multiple_choice' && question.options_list) {
                    const correctAnswer = question.answer;
                    const optionsList = question.options_list;
                    const unshuffled = [correctAnswer];
                    optionsList.forEach(opt => {
                        if (opt !== correctAnswer) {
                            unshuffled.push(opt);
                        }
                    });
                    mcOptionsInput.value = unshuffled.join('\n');
                } else {
                    answerInput.value = question.answer || '';
                }
                
                currentImagePath = question.image_path || null;
                currentAudioPath = question.audio_path || null;
                
                if (currentImagePath) {
                    imagePreviewImg.src = `/uploads/${escapeHtml(currentImagePath)}`;
                    imagePreview.style.display = 'block';
                    removeImageBtn.style.display = 'inline-block';
                } else {
                    imagePreview.style.display = 'none';
                    removeImageBtn.style.display = 'none';
                }
                
                if (currentAudioPath) {
                    audioPreviewPlayer.src = `/uploads/${escapeHtml(currentAudioPath)}`;
                    audioPreview.style.display = 'block';
                    removeAudioBtn.style.display = 'inline-block';
                } else {
                    audioPreview.style.display = 'none';
                    removeAudioBtn.style.display = 'none';
                }
                
                modal.style.display = 'block';
            } else {
                showToast('Error loading question: ' + (data.error || 'Unknown error'), true);
            }
        } catch (error) {
            console.error('Error:', error);
            showToast('Error loading question', true);
        }
    }
    
    addQuestionForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        clearModalError();
        
        const questionType = questionTypeSelect.value;
        let answer = '';
        let options = '[]';
        
        const categoryVal = document.getElementById('category').value.trim();
        const valueVal = parseInt(document.getElementById('value').value, 10);
        const questionTextVal = document.getElementById('question_text').value.trim();
        
        if (!categoryVal || categoryVal.length > 100) {
            showModalError('Category is required and must be between 1 and 100 characters.');
            return;
        }
        if (isNaN(valueVal) || valueVal < 1 || valueVal > 10000) {
            showModalError('Value must be between 1 and 10000.');
            return;
        }
        if (!questionTextVal || questionTextVal.length > 2000) {
            showModalError('Question text is required and cannot exceed 2000 characters.');
            return;
        }
        
        if (questionType === 'multiple_choice') {
            const optionsText = mcOptionsInput.value.trim();
            const optionsList = optionsText.split('\n').map(opt => opt.trim()).filter(opt => opt);
            if (optionsList.length < 2 || optionsList.length > 6) {
                showModalError('Multiple choice questions need between 2 and 6 non-empty options.');
                return;
            }
            const uniqueOptions = new Set(optionsList.map(o => o.toLowerCase()));
            if (uniqueOptions.size !== optionsList.length) {
                showModalError('Multiple choice options must be distinct.');
                return;
            }
            answer = optionsList[0];
            options = JSON.stringify(optionsList);
        } else {
            answer = answerInput.value.trim();
            if (!answer || answer.length > 500) {
                showModalError('Answer is required and cannot exceed 500 characters.');
                return;
            }
        }
        
        const formData = new FormData();
        formData.append('category', categoryVal);
        formData.append('value', valueVal);
        formData.append('question_text', questionTextVal);
        formData.append('answer', answer);
        formData.append('question_type', questionType);
        formData.append('options', options);
        formData.append('alternate_answers', questionType === 'multiple_choice' ? '' : document.getElementById('alternate_answers').value.trim());
        
        if (imageFileInput.files[0]) {
            formData.append('image_file', imageFileInput.files[0]);
        }
        if (audioFileInput.files[0]) {
            formData.append('audio_file', audioFileInput.files[0]);
        }
        
        if (isEditMode) {
            if (!imageFileInput.files[0] && !currentImagePath && imagePreview.style.display === 'none') {
                formData.append('remove_image', 'true');
            }
            if (!audioFileInput.files[0] && !currentAudioPath && audioPreview.style.display === 'none') {
                formData.append('remove_audio', 'true');
            }
        } else {
            formData.append('game_id', gameId);
        }
        
        try {
            let url = isEditMode ? `/host/update_question/${editQuestionIdInput.value}` : '/host/add_question';
            
            const response = await fetch(url, {
                method: 'POST',
                body: formData
            });
            
            const data = await response.json();
            
            if (data.success) {
                modal.style.display = 'none';
                resetToAddMode();
                showToast(isEditMode ? 'Question updated successfully!' : 'Question added successfully!');
                setTimeout(() => location.reload(), 1000);
            } else {
                showModalError(data.error || 'Unknown error occurred.');
            }
        } catch (error) {
            console.error('Error:', error);
            showModalError('Network or server error while saving question.');
        }
    });
    
    document.querySelectorAll('.delete-question-btn').forEach(btn => {
        btn.addEventListener('click', async function() {
            const questionId = this.dataset.questionId;
            if (confirm('Are you sure you want to delete this question?')) {
                try {
                    const response = await fetch(`/host/delete_question/${questionId}`, {
                        method: 'POST'
                    });
                    const data = await response.json();
                    if (data.success) {
                        showToast('Question deleted successfully!');
                        setTimeout(() => location.reload(), 1000);
                    } else {
                        showToast('Error deleting question: ' + (data.error || 'Unknown error'), true);
                    }
                } catch (error) {
                    console.error('Error:', error);
                    showToast('Error deleting question', true);
                }
            }
        });
    });
}
