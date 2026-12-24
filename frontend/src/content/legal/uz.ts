import { STARPAY_LEGAL, starpayContactLines } from "@/content/legal/operator";
import type { LegalBundle } from "@/types/legal";

const tg = STARPAY_LEGAL.supportTelegram;
const email = STARPAY_LEGAL.supportEmail;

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
      updated: "25.12.2026",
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
            "Yulduzlar va Premium o‘zingizga yoki sovg‘a, Telegram sovg‘alari username bo‘yicha.",
          ],
        },
        {
          heading: "Narx va to‘lov",
          paragraphs: [
            "Yakuniy summa buyurtma berilganda ko‘rinadi. Ilovada ko‘rsatilgan usul bilan vaqtida to‘lang.",
            "Katta hajmda yulduzlar va Premium uchun chegirma bo‘lishi mumkin. Narxlarda o‘zgarish bo‘lishi mumkin.",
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
            "To‘liq qoidalar qaytarish siyosatida. Buyurtma, to‘lov yoki yetkazishda xato bo‘lsa, qo‘llab-quvvatlashga yozing va buyurtma raqamini ko‘rsating.",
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
    refunds: {
      slug: "refunds",
      title: "Qaytarish siyosati",
      intro:
        "Buyurtmani qachon bekor qilish mumkin, pul odatda qachon qaytarilmaydi va xato bo‘lsa qayerga yozish kerak.",
      updated: "25.12.2026",
      sections: [
        {
          heading: "Buyurtma hali to‘lanmagan bo‘lsa",
          paragraphs: [
            "To‘lovni kutayotgan buyurtmani ilovada bekor qilish mumkin. Pul yechilmagan bo‘lsa, qaytaradigan narsa yo‘q.",
          ],
        },
        {
          heading: "Mahsulot allaqachon yetkazilgan bo‘lsa",
          paragraphs: [
            "Yulduzlar, Premium yoki sovg‘a Telegramga o‘tgach, to‘lovni qaytarish odatda mumkin emas.",
            "Username noto‘g‘ri ko‘rsatilgan va mahsulot shu qabul qiluvchiga yetgan bo‘lsa, uni qaytarib ololmaymiz.",
          ],
        },
        {
          heading: "Sovg‘a yetkazilmagan bo‘lsa",
          paragraphs: [
            "To‘langan sovg‘ani yuborib bo‘lmasa, buyurtma bekor qilinishi va sovg‘a narxi StarPay balansiga yulduzlar bo‘lib qaytishi mumkin. Bu kartaga pul qaytarish emas.",
            "Balans to‘ldirilmasa yoki buyurtma holati tushunarsiz bo‘lsa, qo‘llab-quvvatlashga yozing.",
          ],
        },
        {
          heading: "To‘lovda muammo bo‘lsa",
          paragraphs: [
            "Ikki marta to‘lagan bo‘lsangiz, summa noto‘g‘ri bo‘lsa, pul ketib buyurtma to‘langan deb belgilanmasa yoki mahsulot kelmasa, qo‘llab-quvvatlashga yozing.",
            "Kartaga avtomatik qaytarish yo‘q. Bunday holatlarni to‘lov tasdig‘i bo‘yicha qo‘lda ko‘rib chiqamiz.",
          ],
        },
        {
          heading: "Boshqa har qanday xato",
          paragraphs: [
            "Buyurtma, to‘lov yoki yetkazishda xato bo‘lsa, qo‘llab-quvvatlashga yozing. Pul allaqachon ketgan bo‘lsa, javob olmaguncha yangi buyurtma yaratmang.",
          ],
        },
        {
          heading: "Murojaatda nima ko‘rsatish kerak",
          paragraphs: [
            "Buyurtma raqami, summa, to‘lov vaqti va chek yoki o‘tkazma skrinshoti.",
          ],
        },
        {
          heading: "Qayerga yozish",
          paragraphs: [
            `Telegram ${tg} yoki email ${email}. Ilovadagi qo‘llab-quvvatlashni ham ochish mumkin.`,
          ],
        },
        {
          heading: "Murojaat qanday ko‘rib chiqiladi",
          paragraphs: [
            "Murojaatlarni qo‘lda ko‘rib chiqamiz. Muddat to‘lov va bankka bog‘liq. Darhol qaytarishni va’da qilmaymiz.",
          ],
        },
      ],
    },
  },
};