/* The form that opens a statement: choosing or dropping a PDF, typing its password, and saying what went wrong. */

const LIMIT_MB = 16;
const emptyDrop = { title: $('dropTitle').textContent, hint: $('dropHint').textContent };
if (matchMedia('(pointer: coarse)').matches) Object.assign(emptyDrop, { title: 'Choose your statement PDF', hint: `Up to ${LIMIT_MB} MB` });
let chosenFile = null;
showChosenFile();

function uploadProblem(message) {
    $('uploadError').textContent = message;
    $('uploadError').hidden = !message;
}

function showChosenFile() {
    $('dropTitle').textContent = chosenFile?.name ?? emptyDrop.title;
    $('dropHint').textContent = chosenFile ? 'Ready. Choose a different file' : emptyDrop.hint;
    $('dropIcon').setAttribute('href', chosenFile ? '#icon-check' : '#icon-file');
}

function chooseFile(file) {
    if (!file) return;
    if (file.type !== 'application/pdf' && !/\.pdf$/i.test(file.name)) return uploadProblem('That isn\'t a PDF. Choose the statement PDF that your bank emails you.');
    if (file.size > LIMIT_MB * 1024 * 1024) return uploadProblem(`That file is over ${LIMIT_MB} MB, which is too big for a statement.`);
    chosenFile = file;
    uploadProblem('');
    showChosenFile();
    $('passwordInput').focus();
}

/** Forgets the file and its password. */
function clearForm() {
    chosenFile = null;
    $('uploadForm').reset();
    showChosenFile();
}

/** Runs open(file, password) when someone sends the form. If it throws an error, its message shows in the form. */
function onStatement(open, engraving) {
    $('uploadForm').addEventListener('submit', async event => {
        event.preventDefault();
        if (!chosenFile) return uploadProblem('Choose your statement PDF first.');
        const button = $('parseBtn'), label = button.textContent;
        uploadProblem('');
        button.disabled = true;
        button.textContent = 'Reading your statement…';
        engraving.setBusy(true);
        try {
            await open(chosenFile, $('passwordInput').value);
        } catch (error) {
            uploadProblem(error.message);
            if (/password/i.test(error.message)) $('passwordInput').select();
        } finally {
            button.disabled = false;
            button.textContent = label;
            engraving.setBusy(false);
        }
    });
}

$('fileInput').addEventListener('change', event => chooseFile(event.target.files[0]));

// Drop anywhere on the page, so a near miss doesn't make the browser leave to open the PDF
addEventListener('dragover', event => {
    event.preventDefault();
    $('uploadArea').classList.add('is-over');
});
addEventListener('dragleave', event => { if (!event.relatedTarget) $('uploadArea').classList.remove('is-over'); });
addEventListener('drop', event => {
    event.preventDefault();
    $('uploadArea').classList.remove('is-over');
    if (document.body.dataset.view === 'start') chooseFile(event.dataTransfer.files[0]);
});

$('showPassword').addEventListener('click', event => {
    const show = $('passwordInput').type === 'password';
    $('passwordInput').type = show ? 'text' : 'password';
    event.target.textContent = show ? 'Hide' : 'Show';
    event.target.setAttribute('aria-pressed', show);
});
