/**
 * Zero-Cost Visitor & Transmission Logger for gvn2307.github.io
 *
 * Writes directly to TWO real .txt files in your Google Drive:
 *   - visitor_logs.txt   (page visits: timestamp, IP, page, referrer, screen, UA)
 *   - transmissions.txt  (contact form "TRANSMIT DATA" submissions)
 *
 * Setup (takes ~2 minutes, $0 forever):
 * 1. Go to https://script.google.com -> New project
 * 2. Paste this entire file into Code.gs and Save
 * 3. Click Deploy -> New deployment -> Select type: Web app
 *    - Execute as: Me
 *    - Who has access: Anyone
 * 4. Copy the generated Web app URL (ends in /exec)
 * 5. Paste that URL into templates/base.html inside window.LOGGING_CONFIG.endpoint
 * 6. Run `python freeze.py` and push to gvn2307.github.io / GitLab
 */

const VISITOR_FILE_NAME = 'visitor_logs.txt';
const TRANSMISSION_FILE_NAME = 'transmissions.txt';

function getOrCreateFile(name, header) {
  const files = DriveApp.getFilesByName(name);
  if (files.hasNext()) {
    return files.next();
  }
  return DriveApp.createFile(name, header + '\n', MimeType.PLAIN_TEXT);
}

function appendLine(fileName, header, line) {
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const file = getOrCreateFile(fileName, header);
    const current = file.getBlob().getDataAsString('UTF-8');
    file.setContent(current + line + '\n');
  } finally {
    lock.releaseLock();
  }
}

function clean(val, maxLen) {
  return String(val || '')
    .replace(/[\r\n]+/g, ' ')
    .trim()
    .slice(0, maxLen || 300);
}

function doPost(e) {
  try {
    const raw = (e && e.postData && e.postData.contents) ? e.postData.contents : '{}';
    const data = JSON.parse(raw);
    const now = new Date().toISOString();

    if (data.type === 'transmission') {
      const name = clean(data.name, 100);
      const email = clean(data.email, 100);
      const message = String(data.message || '').trim().slice(0, 5000);
      const ip = clean(data.ip || 'unknown', 64);
      const page = clean(data.page || '/contact.html', 200);

      if (!name || !email || !message) {
        return ContentService
          .createTextOutput(JSON.stringify({ status: 'error', message: 'Missing fields' }))
          .setMimeType(ContentService.MimeType.JSON);
      }

      const entry = [
        '[' + now + '] IP: ' + ip + ' | PAGE: ' + page,
        'Name: ' + name,
        'Email: ' + email,
        'Message: ' + message,
        '------------------------------------------------------------'
      ].join('\n');

      appendLine(
        TRANSMISSION_FILE_NAME,
        '# CyberPortfolio Transmissions Log\n# ------------------------------------------------------------',
        entry
      );
    } else {
      const ip = clean(data.ip || 'unknown', 64);
      const page = clean(data.page || '/', 200);
      const ref = clean(data.referrer || 'direct', 300) || 'direct';
      const screen = clean(data.screen || 'unknown', 40);
      const ua = clean(data.userAgent || 'unknown', 300);

      const line = '[' + now + '] IP=' + ip + ' | PAGE=' + page + ' | REF=' + ref + ' | SCREEN=' + screen + ' | UA=' + ua;

      appendLine(
        VISITOR_FILE_NAME,
        '# CyberPortfolio Visitor Logs\n# Format: [ISO Timestamp] IP=... | PAGE=... | REF=... | SCREEN=... | UA=...\n# ------------------------------------------------------------',
        line
      );
    }

    return ContentService
      .createTextOutput(JSON.stringify({ status: 'ok' }))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService
      .createTextOutput(JSON.stringify({ status: 'error', message: String(err) }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}

function doGet() {
  return ContentService
    .createTextOutput('CyberPortfolio Logger Active')
    .setMimeType(ContentService.MimeType.TEXT);
}
