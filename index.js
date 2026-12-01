const { default: makeWASocket, useMultiFileAuthState, DisconnectReason } = require('@whiskeysockets/baileys');
const express = require('express');
const pino = require('pino');
const app = express();

let sock = null;
let pairingCode = null;
let isConnected = false;

async function startBot() {
  const { state, saveCreds } = await useMultiFileAuthState('./auth');
  sock = makeWASocket({ auth: state, logger: pino({ level: 'silent' }), printQRInTerminal: false, browser: ['S.A.D.H', 'Chrome', '1.0'] });
  sock.ev.on('creds.update', saveCreds);
  sock.ev.on('connection.update', async (update) => {
    const connection = update.connection;
    if (connection === 'open') { isConnected = true; pairingCode = null; console.log('CONNECTED'); }
    if (connection === 'close') {
      isConnected = false;
      const shouldReconnect = update.lastDisconnect?.error?.output?.statusCode !== DisconnectReason.loggedOut;
      if (shouldReconnect) startBot();
    }
  });
  sock.ev.on('messages.upsert', async (data) => {
    const msg = data.messages[0];
    if (!msg.message || msg.key.fromMe) return;
    const text = msg.message.conversation || msg.message.extendedTextMessage?.text || '';
    if (text.toLowerCase().includes('السلام') || text.toLowerCase() === 'hi') {
      await sock.sendMessage(msg.key.remoteJid, { text: 'وعليكم السلام! اهلا فيك في متجر S.A.D.H' });
    }
  });
}
startBot();

app.get('/', (req, res) => {
  if (isConnected) return res.send('<h1 style="text-align:center">البوت مربوط وشغال</h1>');
  let codeHtml = '';
  if (pairingCode) {
    codeHtml = '<h1 style="font-size:50px; letter-spacing:5px">' + pairingCode + '</h1><p>انسخ هذا الكود وادخله في واتساب</p>';
  }
  res.send(
    '<div style="text-align:center; font-family:sans-serif; margin-top:50px">' +
    '<h1>ربط بوت S.A.D.H</h1>' +
    '<p>اكتب رقم المتجر مع مفتاح اليمن 967 بدون + وبدون صفر</p>' +
    '<p>مثال: 967777123456</p>' +
    '<form action="/pair">' +
    '<input name="number" placeholder="9677xxxxxxxx" style="padding:12px; font-size:18px; width:250px; text-align:center" required>' +
    '<br><br>' +
    '<button style="padding:12px 30px; font-size:18px; background:#25D366; color:white; border:none; border-radius:10px">طلع لي الكود</button>' +
    '</form>' + codeHtml + '</div>'
  );
});

app.get('/pair', async (req, res) => {
  try {
    let number = req.query.number.replace(/[^0-9]/g, '');
    if (!number.startsWith('967')) number = '967' + number.replace(/^0+/, '');
    if (!sock) return res.send('البوت لسه ما اشتغل، حدث بعد 10 ثواني');
    if (isConnected) return res.redirect('/');
    pairingCode = await sock.requestPairingCode(number);
    res.redirect('/');
  } catch (e) {
    console.log(e);
    res.send('<h1>صار خطأ، حدث الصفحة وحاول مرة ثانية بعد 20 ثانية</h1><a href="/">رجوع</a>');
  }
});

app.listen(process.env.PORT || 3000, () => console.log('Server running'));
