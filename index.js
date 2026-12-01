const { default: makeWASocket, useMultiFileAuthState, DisconnectReason } = require('@whiskeysockets/baileys');
const express = require('express');
const QRCode = require('qrcode');
const fs = require('fs');
const pino = require('pino');

const app = express();
let qrCodeData = '';
let sock = null;

let products = [];
if (fs.existsSync('./products.json')) {
  try { products = JSON.parse(fs.readFileSync('./products.json')); } catch(e){ products = []; }
}
function saveProducts(){
  fs.writeFileSync('./products.json', JSON.stringify(products, null, 2));
}

app.get('/', async (req, res) => {
  if (!qrCodeData) return res.send('<h2 style="text-align:center;font-family:Arial">البوت شغال ✅<br>اذا ما طلع باركود معناه انه مربوط already</h2>');
  const qrImg = await QRCode.toDataURL(qrCodeData);
  res.send(`<div style="text-align:center;font-family:Arial"><h2>S.A.D.H - امسح الباركود بالرقم الثاني</h2><img src="${qrImg}" style="width:300px"><p>افتح واتساب الرقم الثاني > الاجهزة المرتبطة > ربط جهاز > امسح</p></div>`);
});

const PORT = process.env.PORT || 3000;
app.listen(PORT, () => console.log('Server on ' + PORT));

async function startBot(){
  const { state, saveCreds } = await useMultiFileAuthState('auth');
  sock = makeWASocket({ auth: state, logger: pino({ level: 'silent' }), printQRInTerminal: true });

  sock.ev.on('connection.update', (update) => {
    const { connection, qr, lastDisconnect } = update;
    if (qr) qrCodeData = qr;
    if (connection === 'open') { console.log('✅ تم الربط!'); qrCodeData = ''; }
    if (connection === 'close') {
      const shouldReconnect = lastDisconnect?.error?.output?.statusCode !== DisconnectReason.loggedOut;
      if (shouldReconnect) startBot();
    }
  });
  sock.ev.on('creds.update', saveCreds);

  sock.ev.on('messages.upsert', async ({ messages }) => {
    const msg = messages[0];
    if (!msg.message || msg.key.fromMe) return;
    const from = msg.key.remoteJid;
    const text = msg.message.conversation || msg.message.extendedTextMessage?.text || '';
    const clean = text.trim();
    const lower = clean.toLowerCase();

    // انت صاحب المتجر تضيف: اضف عطر الخنجر 7000
    if (lower.startsWith('اضف ')) {
      const parts = clean.split(' ');
      const price = parts[parts.length - 1];
      const name = parts.slice(1, -1).join(' ');
      if (!name || isNaN(price)) {
        await sock.sendMessage(from, { text: 'الصيغة غلط ❌\nاكتب كذا:\nاضف عطر الخنجر 7000' });
        return;
      }
      const existing = products.find(p => p.name === name);
      if (existing) existing.price = Number(price);
      else products.push({ name, price: Number(price) });
      saveProducts();
      await sock.sendMessage(from, { text: `✅ تمت إضافة المنتج\n${name} - بسعر ${price}\n\nالحين أي زبون يسأل عنه، البوت بيرد عليه.` });
      return;
    }

    if (lower === 'القائمة' || lower === 'المنتجات') {
      if (products.length === 0) { await sock.sendMessage(from, { text: 'القائمة فاضية لسه، اضف منتج بـ:\nاضف اسم المنتج السعر' }); return; }
      let list = '🛍️ قائمة المنتجات:\n\n';
      products.forEach((p,i)=> list += `${i+1}. ${p.name} - ${p.price}\n`);
      await sock.sendMessage(from, { text: list });
      return;
    }

    if (lower.startsWith('حذف ')) {
      const name = clean.replace('حذف ', '').trim();
      products = products.filter(p => p.name !== name);
      saveProducts();
      await sock.sendMessage(from, { text: `تم حذف ${name} ✅` });
      return;
    }

    // الزبون يسأل
    let found = null;
    for (let p of products) {
      const words = p.name.split(' ');
      if (words.some(w => w.length > 2 && lower.includes(w.toLowerCase()))) {
        if (lower.includes('موجود') || lower.includes('هل') || lower.includes('عندك') || lower.includes('في') || lower.includes('؟') || lower.includes('?') || lower.includes('السلام')) {
          found = p; break;
        }
      }
    }

    if (found) {
      await sock.sendMessage(from, { text: `وعليكم السلام اخي 🌹\nايوه موجود ✅\n\n${found.name} بسعر ${found.price}\n\nتبي احجز لك واحد؟` });
      return;
    }

    if (lower.includes('موجود') || lower.includes('هل') || lower.includes('عندك') || lower.includes('السلام')) {
      if (products.length === 0) {
        await sock.sendMessage(from, { text: 'وعليكم السلام اخي 🌹\nاهلا فيك في المتجر، ايش المنتج اللي تدور عليه؟' });
        return;
      }
      let alt = 'والله يا غالي، هذا المنتج خلص عندنا 😔\n\nبس عندنا هذي المنتجات المتوفرة:\n\n';
      products.slice(0,5).forEach(p => alt += `• ${p.name} - ${p.price}\n`);
      alt += '\nتحب تشوف واحد منهم؟';
      await sock.sendMessage(from, { text: alt });
      return;
    }

    if (lower.includes('السلام')) {
      await sock.sendMessage(from, { text: 'وعليكم السلام ورحمة الله 🌹\nاهلا فيك في المتجر، ايش المنتج اللي تدور عليه؟\nاكتب اسم المنتج وانا اشيك لك اذا موجود.' });
    }
  });
}
startBot();
