import { STARPAY_LEGAL, starpayContactLines } from "@/content/legal/operator";
import type { LegalBundle } from "@/types/legal";

const tg = STARPAY_LEGAL.supportTelegram;
const email = STARPAY_LEGAL.supportEmail;

export const legalEn: LegalBundle = {
  ui: {
    updatedLabel: "Updated",
  },
  docs: {
    terms: {
      slug: "terms",
      title: "Terms of use",
      intro:
        "How StarPay works and what you agree to when you buy from us.",
      updated: "25.12.2026",
      sections: [
        {
          heading: "Who we are",
          paragraphs: starpayContactLines("en"),
        },
        {
          heading: "How to use StarPay",
          paragraphs: [
            "The shop runs as a Telegram Mini App. You sign in and pay through Telegram.",
          ],
        },
        {
          heading: "What we sell",
          paragraphs: [
            "Telegram Stars and Premium for you or as a gift, Telegram gifts to a username.",
          ],
        },
        {
          heading: "Price and payment",
          paragraphs: [
            "You see the total when you place an order. Pay on time using a method shown in the app.",
            "Volume discounts may apply to Stars and Premium. Prices can change from time to time.",
          ],
        },
        {
          heading: "Delivery",
          paragraphs: [
            "Everything is delivered in Telegram. Double-check the recipient username before you pay.",
            "It usually takes minutes. If something fails, contact support with your order number.",
          ],
        },
        {
          heading: "Refunds",
          paragraphs: [
            "Full rules are in the refund policy. If something goes wrong with an order, payment or delivery, contact support and include the order number.",
          ],
        },
        {
          heading: "Fair use",
          paragraphs: [
            "No fraud, no abusing payments or other users. We may limit operations if we see risk.",
            "Follow Telegram rules and the law.",
          ],
        },
        {
          heading: "Other",
          paragraphs: [
            "Telegram, banks and payment services sometimes fail. We help where we can but do not control them.",
            "We may update these terms.",
            `Questions? Telegram ${tg}.`,
          ],
        },
      ],
    },
    privacy: {
      slug: "privacy",
      title: "Privacy policy",
      intro:
        "What data we need to run the service and how we keep it safe. We do not sell your data to advertisers.",
      updated: STARPAY_LEGAL.legalUpdated,
      sections: [
        {
          heading: "Who processes data",
          paragraphs: starpayContactLines("en"),
        },
        {
          heading: "What we collect",
          paragraphs: [
            "After Telegram sign-in: your id, username, name if Telegram shares it, language.",
            "In StarPay: language and profile settings, orders, amounts, gift or Stars recipients.",
            "For stability and security: basic browser and session info.",
          ],
        },
        {
          heading: "Why",
          paragraphs: [
            "To sign you in, take payment, fulfill orders, reply in support, and protect the service from abuse.",
          ],
        },
        {
          heading: "Who we share with",
          paragraphs: [
            "Partners who help deliver goods or accept payment: Telegram, payment and tech providers, only as needed.",
            "We do not sell personal data for advertising.",
          ],
        },
        {
          heading: "How long we keep it",
          paragraphs: [
            "While your account exists and we need order history, support, and records. Then we delete or anonymize when we can.",
          ],
        },
        {
          heading: "Your choices",
          paragraphs: [
            "Ask support to fix profile data.",
            `Data questions: Telegram ${tg}.`,
          ],
        },
        {
          heading: "Security",
          paragraphs: [
            "Data is sent over a secure connection. Your in-app session is kept in protected cookies.",
          ],
        },
      ],
    },
    cookies: {
      slug: "cookies",
      title: "Cookie notice",
      intro:
        "Cookies and browser storage are used for your language and Mini App session.",
      updated: STARPAY_LEGAL.legalUpdated,
      sections: [
        {
          heading: "Cookies",
          paragraphs: [
            "A language cookie remembers ru, uz, or en.",
            "Session cookies keep you signed in inside the Mini App.",
          ],
        },
        {
          heading: "Browser storage",
          paragraphs: [
            "Language and session helpers may live in localStorage or sessionStorage until you clear the site in your browser.",
          ],
        },
        {
          heading: "Analytics",
          paragraphs: [
            "We use basic usage stats on our own servers. We do not use third-party ad pixels.",
          ],
        },
        {
          heading: "How to reset",
          paragraphs: [
            "Clear site data in the browser or log out in the app and open it again from the bot.",
            `Questions? Telegram ${tg}.`,
          ],
        },
      ],
    },
    refunds: {
      slug: "refunds",
      title: "Refund policy",
      intro:
        "When an order can be cancelled, when payment is usually not returned, and where to write if something goes wrong.",
      updated: "25.12.2026",
      sections: [
        {
          heading: "If the order is not paid yet",
          paragraphs: [
            "An order that is still waiting for payment can be cancelled in the app. If no money was taken, there is nothing to refund.",
          ],
        },
        {
          heading: "If the product is already delivered",
          paragraphs: [
            "After Stars, Premium or a gift is credited in Telegram, the payment usually cannot be returned.",
            "If the username was wrong and the product already reached that recipient, we cannot take it back.",
          ],
        },
        {
          heading: "If a gift was not delivered",
          paragraphs: [
            "If a paid gift could not be sent, the order may be cancelled and the gift price may be credited as Stars to the StarPay balance. This is not a refund to the card.",
            "If the balance was not credited, or you do not understand the order status, contact support.",
          ],
        },
        {
          heading: "If something is wrong with the payment",
          paragraphs: [
            "If you paid twice, sent the wrong amount, money left your account but the order was not marked paid, or the product did not arrive, contact support.",
            "There is no automatic refund to the card. We review these cases by hand using proof of payment.",
          ],
        },
        {
          heading: "Any other error",
          paragraphs: [
            "If there is an error with the order, payment or delivery, contact support. If money has already left your account, do not create a new order until you get a reply.",
          ],
        },
        {
          heading: "What to include",
          paragraphs: [
            "The order number, amount, payment time, and a receipt or screenshot of the transfer.",
          ],
        },
        {
          heading: "Where to write",
          paragraphs: [
            `Telegram ${tg} or email ${email}. You can also open Support in the app.`,
          ],
        },
        {
          heading: "How we review a request",
          paragraphs: [
            "We review requests by hand. Timing depends on the payment and the bank. We do not promise an instant refund.",
          ],
        },
      ],
    },
  },
};