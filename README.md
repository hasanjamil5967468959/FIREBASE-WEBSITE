# Firebase Guard — Local Console

Telegram বটের বদলে, একই Firebase-guard ফাংশনালিটি এখন একটা লোকাল ওয়েব কনসোল থেকে চালানো যাবে।

## চালানো

```bash
pip install -r requirements.txt
python app.py
```

ব্রাউজারে `http://127.0.0.1:5000` খুলুন — কোনো লগ-ইন/token লাগবে না। প্রথম স্ক্রিনে আপনার Firebase Realtime Database-এর লিংক পেস্ট করলেই সেটা কানেক্ট হয়ে সরাসরি ড্যাশবোর্ড খুলে যাবে। ID ফাঁকা রাখলে প্রজেক্ট নাম থেকে auto তৈরি হয়ে যায়।

## কী করতে পারবেন
- Firebase Realtime Database যুক্ত করা (ID + URL)
- Firebase-এর ভেতরের ফোল্ডার ব্রাউজ করা (ক্লিক করে ঢোকা যায়)
- যেকোনো ফোল্ডার **Protect** করা — প্রতি ৫ সেকেন্ডে (ডিফল্ট) চেক হয়, কেউ বদলালে আগের অবস্থায় auto-restore হয়ে যায়
- Snapshot রিফ্রেশ / Unprotect / Database সরানো
- নিচে live alert feed — কবে কোন path restore হলো তার লগ

## কনফিগ (env var, optional)
- `WATCH_INTERVAL` — সেকেন্ডে watchdog interval (default 5)

## নিরাপত্তা নোট
এখানে কোনো লগ-ইন/password নেই, তাই এটা শুধু **127.0.0.1**-এ, নিজের মেশিনে চালানোর জন্য। এই অ্যাপ অন্য কোনো নেটওয়ার্ক বা ইন্টারনেটে expose করবেন না — যে কেউ পেজটা খুলতে পারলে এখানে যোগ করা সব Firebase-এর উপর সম্পূর্ণ control পেয়ে যাবে (দেখা, বদলানো, protect/unprotect করা)।

## ফাইল
- `app.py` — Flask backend + watchdog thread
- `templates/index.html` — ড্যাশবোর্ড UI
- `firebase_guard_data.json` — ডাটা সেভ হবে (auto-তৈরি হয়)
