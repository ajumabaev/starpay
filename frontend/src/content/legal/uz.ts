import { STARPAY_LEGAL, starpayContactLines } from "@/content/legal/operator";
import type { LegalBundle } from "@/types/legal";

const tg = STARPAY_LEGAL.supportTelegram;

export const legalUz: LegalBundle = {
  ui: {
    updatedLabel: "Yangilangan",
  },
  docs: {
    terms: {
      slug: "terms",
      title: "Foydalanish shartlari",
      intro:
        "StarPay qanday ishlaydi va xarid qilganda nimalarga rozilik bildirasiz.",
      updated: STARPAY_LEGAL.legalUpdated,
      sections: [
        {
          heading: "Kim biz",
          paragraphs: starpayContactLines("uz"),
        },
        {
          heading: "Qanday foydalanish",
          paragraphs: [
            "Do‘kon Telegram Mini App ichida. Kirish va to‘lov faqat Telegram orqali.",
          ],
        },
        {
          heading: "Nimalar bor",
          paragraphs: [
            "Stars va Premium o‘zingizga yoki sovg‘a, Telegram sovg‘alari username bo‘yicha, NFT va bozor funksiyalari ilovada yoqilgan bo‘lsa.",
          ],
        },
        {
          heading: "Narx va to‘lov",
          paragraphs: [
            "Yakuniy summa buyurtma berilganda ko‘rinadi. Ilovada ko‘rsatilgan usul bilan vaqtida to‘lang.",
            "Katta hajmda Stars va Premium uchun chegirma bo‘lishi mumkin. Narxlarda o‘zgarish bo‘lishi mumkin.",
          ],
        },
        {
          heading: "Yetkazish",
          paragraphs: [
            "Hammasi Telegramda yetiladi. username ni tekshiring, xato bo‘lsa, hisoblanganini qaytarib bo‘lmaydi.",
            "Odatda bir necha daqiqa. Muammo bo‘lsa, buyurtma raqami bilan qo‘llab-quvvatlashga yozing.",
          ],
        },
        {
          heading: "Qaytarish",
          paragraphs: [
            "Stars, Premium, sovg‘a yoki NFT hisobga o‘tgach, pulni qaytarish odatda mumkin emas.",
            "Ikki marta to‘lagan bo‘lsangiz, summa noto‘g‘ri bo‘lsa yoki pul ketib mahsulot kelmasa, darhol to‘lov cheki bilan yozing.",
          ],
        },
        {
          heading: "Halol foydalanish",
          paragraphs: [
            "Firibgarlik va xizmatni suiiste’mol qilish taqiqlanadi. Xavf bo‘lsa, operatsiyalarni cheklashimiz mumkin.",
            "Telegram qoidalari va qonunlarga rioya qiling.",
          ],
        },
        {
          heading: "Boshqa",
          paragraphs: [
            "Telegram, banklar va to‘lov tizimlari ba’zan uziladi. Yordam beramiz, lekin ularni to‘liq boshqarmaymiz.",
            "Shartlar yangilanishi mumkin.",
            `Savollar: Telegram ${tg}.`,
          ],
        },
      ],
    },
    privacy: {
      slug: "privacy",
      title: "Maxfiylik siyosati",
      intro:
        "Xizmat ishlashi uchun qanday ma’lumotlar kerak va ularni qanday saqlaymiz. Ma’lumotlarni reklamachilarga sotmaymiz.",
      updated: STARPAY_LEGAL.legalUpdated,
      sections: [
        {
          heading: "Kim qayta ishlaydi",
          paragraphs: starpayContactLines("uz"),
        },
        {
          heading: "Nimalarni olamiz",
          paragraphs: [
            "Telegram orqali kirgandan keyin: id, username, ism (agar Telegram bersa), til.",
            "StarPayda: til va profil, buyurtmalar, summalar, qabul qiluvchi.",
            "Barqarorlik va xavfsizlik uchun: brauzer va sessiya haqida asosiy ma’lumot.",
          ],
        },
        {
          heading: "Nima uchun",
          paragraphs: [
            "Kirish, to‘lov, buyurtmani bajarish, yordam berish va xizmatni himoya qilish uchun.",
          ],
        },
        {
          heading: "Kimga beramiz",
          paragraphs: [
            "Faqat yetkazish yoki to‘lov uchun kerak bo‘lganlar: Telegram, to‘lov va texnik hamkorlar.",
            "Shaxsiy ma’lumotni reklama uchun sotmaymiz.",
          ],
        },
        {
          heading: "Qancha saqlaymiz",
          paragraphs: [
            "Akkaunt va buyurtmalar tarixi kerak bo‘lguncha. Keyin qonunga muvofiq o‘chiramiz yoki anonimlashtiramiz.",
          ],
        },
        {
          heading: "Sizning tanlovingiz",
          paragraphs: [
            "Profilni tuzatish uchun qo‘llab-quvvatlashga yozing.",
            `Ma’lumotlar: Telegram ${tg}.`,
          ],
        },
        {
          heading: "Xavfsizlik",
          paragraphs: [
            "Ma’lumotlar himoyalangan ulanish orqali uzatiladi. Ilovadagi sessiya himoyalangan cookie larda saqlanadi.",
          ],
        },
      ],
    },
    cookies: {
      slug: "cookies",
      title: "Cookie haqida",
      intro:
        "Cookie va brauzer xotirasi til va Mini App sessiyasi uchun ishlatiladi.",
      updated: STARPAY_LEGAL.legalUpdated,
      sections: [
        {
          heading: "Cookie",
          paragraphs: [
            "Til cookie si ru, uz yoki en ni saqlaydi.",
            "Sessiya cookie lari Mini App da kirishni saqlaydi.",
          ],
        },
        {
          heading: "Brauzer xotirasi",
          paragraphs: [
            "Til va sessiya localStorage yoki sessionStorage da turishi mumkin, brauzerda sayt ma’lumotlarini tozalaguncha.",
          ],
        },
        {
          heading: "Analitika",
          paragraphs: [
            "O‘z serverlarimizda umumiy statistikadan foydalanamiz. Uchinchi tomonga reklama piksellari yo‘q.",
          ],
        },
        {
          heading: "Qanday tozalash",
          paragraphs: [
            "Brauzerda sayt ma’lumotlarini tozalang yoki ilovadan chiqib, bot orqali qayta kiring.",
            `Savollar: Telegram ${tg}.`,
          ],
        },
      ],
    },
  },
};