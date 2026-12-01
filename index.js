const { default: makeWASocket, useMultiFileAuthState, DisconnectReason } = require('@whiskeysockets/baileys');
const express = require('express');
const QRCode = require('qrcode');
const pino = require('pino');
const app = express();
let qrCodeData = null;
let isConnected = false;

async function startBot() {
  const { state, saveCreds } = await useMultiFileAuthState('./auth');
  const sock = makeWASocket({ auth: state, logger: pino({ level: 'silent' }), printQRInTerminal: true, browser: ['S.A.D.H', 'Chrome', '1.0'] });
  sock.ev.on('creds.update', saveCreds);
  sock.ev.on('connection.update', async (update) => {
    const { connection, qr } = update;
    if (qr) { qrCodeData = qr; isConnected = false; console.log('QR READY'); }
    if (connection === 'open') { isConnected = true; qrCodeData = null; console.log('CONNECTED'); }
    if (connection === 'close') {
      const shouldReconnect = update.lastDisconnect?.error?.output?.statusCode !== DisconnectReason.loggedOut;
      if (shouldReconnect) startBot();
    }
  });
  sock.ev.on('messages.upsert', async ({ messages }) => {
    const msg = messages[0];
    if (!msg.message || msg.key.fromMe) return;
    const text = msg.message.conversation || msg.message.extendedTextMessage?.text || '';
    if (text.toLowerCase() === 'السلام عليكم' || text.toLowerCase() === 'hi') {
      await sock.sendMessage(msg.key.remoteJid, { text: 'وعليكم السلام! اهلا فيك في متجر S.A.D.H 👌' });
    }
  });
}
startBot();

app.get('/', async (req, res) => {
  if (isConnected) return res.send('<h1>البوت مربوط وشغال ✅</h1>');
  if (qrCodeData) {
    const qrImg = await QRCode.toDataURL(qrCodeData);
    return res.send(`<h1>امسح الباركود</h1><img src="${qrImg}" width="300">`);
  }
  res.send('<h1>انتظر... جاري تجهيز الباركود ⏳ حدث الصفحة بعد 20 ثانية</h1>');
});
app.listen(process.env.PORT || 3000, () => console.log('Server running'));
