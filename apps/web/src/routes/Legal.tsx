import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

// DRAFT: needs local legal review (and BFSA guidance for the food-safety terms) before the
// pilot, per PLAN §1.4 and Phase 9. Keep bn and en saying the same thing.
type Doc = { title: string; draft: string; sections: [string, string[]][] }

const PRIVACY: Record<'bn' | 'en', Doc> = {
  bn: {
    title: 'গোপনীয়তা নীতি',
    draft: 'খসড়া: আইনি পর্যালোচনার আগে চূড়ান্ত নয়।',
    sections: [
      [
        'আমরা কী তথ্য রাখি',
        [
          'আপনার মোবাইল নম্বর (লগইনের জন্য) এবং ভাষার পছন্দ।',
          'প্রতিষ্ঠানের নাম, ধরন, ঠিকানা, ম্যাপের অবস্থান ও যাচাইয়ের কাগজপত্র।',
          'অফার, চাহিদা, অর্ডার, অর্ডারের বার্তা, পৌঁছানোর ছবি ও পরিমাণ।',
          'এআই সহকারীর সাথে কথোপকথন (৩০ দিন, মান যাচাইয়ের জন্য) এবং নোটিফিকেশন।',
        ],
      ],
      [
        'কে কী দেখতে পায়',
        [
          'অনুরোধ গ্রহণের আগে ম্যাপে শুধু আনুমানিক অবস্থান (প্রায় ৩০০ মিটার) দেখানো হয়।',
          'সঠিক ঠিকানা ও ফোন নম্বর শুধু গৃহীত অর্ডারের অপর পক্ষ দেখতে পায়।',
          'যাচাইয়ের কাগজপত্র শুধু উদ্বৃত্তের অ্যাডমিন দেখতে পারেন।',
        ],
      ],
      [
        'যারা আমাদের হয়ে তথ্য প্রক্রিয়া করে',
        [
          'ডাটাবেস (Neon), ফাইল (Cloudflare R2), সার্ভার (Google Cloud), এসএমএস গেটওয়ে (ওটিপি)।',
          'Anthropic (Claude): অফারের লেখা থেকে এআই খসড়া তৈরির জন্য আপনি যে লেখা পাঠান।',
          'মুখে বলে লেখা (মাইক বোতাম): আপনার কথা আপনার ব্রাউজারের ভয়েস সেবা (যেমন Google বা Apple) প্রক্রিয়া করে; আমরা অডিও পাই বা রাখি না।',
          'Google (Gemini) ও OpenRouter-এর মাধ্যমে চলা মডেল: সহকারী চ্যাটে আপনার বার্তা, উত্তর তৈরির জন্য। OpenRouter-এর বিনামূল্যের মডেলের সরবরাহকারীরা এই লেখা সংরক্ষণ বা নিজেদের উন্নয়নে ব্যবহার করতে পারে, তাই চ্যাটে ব্যক্তিগত বা গোপন তথ্য লিখবেন না।',
          'ত্রুটি রিপোর্ট (Sentry): ফোন নম্বর বা আইপি ছাড়া।',
          'আমরা আপনার তথ্য বিক্রি করি না, বিজ্ঞাপনে ব্যবহার করি না।',
        ],
      ],
      [
        'আপনার অধিকার',
        [
          '"আমার অ্যাকাউন্ট" পাতা থেকে আপনার সব তথ্য ডাউনলোড করতে পারেন।',
          'সেখান থেকেই অ্যাকাউন্ট মুছতে পারেন: ফোন নম্বর, নোটিফিকেশন ও এআই কথোপকথন মুছে যায়। অর্ডারের হিসাব ব্যবসায়িক রেকর্ড হিসেবে প্রতিষ্ঠানের কাছে থাকে, তবে আপনার নম্বর ছাড়া।',
          'প্রশ্ন থাকলে অ্যাডমিনের সাথে যোগাযোগ করুন।',
        ],
      ],
    ],
  },
  en: {
    title: 'Privacy policy',
    draft: 'Draft: not final until legal review.',
    sections: [
      [
        'What we keep',
        [
          'Your mobile number (for sign-in) and language preference.',
          "Your organization's name, type, address, map location and verification documents.",
          'Offers, needs, orders, order messages, receipt photos and quantities.',
          'Assistant chats (30 days, for quality review) and notifications.',
        ],
      ],
      [
        'Who sees what',
        [
          'Before a request is accepted, the map shows only an approximate location (about 300 m).',
          'The exact address and phone number are shown only to the other side of an accepted order.',
          'Verification documents are visible only to Udbritto admins.',
        ],
      ],
      [
        'Who processes data for us',
        [
          'Database (Neon), files (Cloudflare R2), servers (Google Cloud), an SMS gateway (OTP).',
          'Anthropic (Claude): the text you send to the AI offer drafter.',
          "Voice typing (mic button): your speech is processed by your browser's speech service (for example Google or Apple); we never receive or keep the audio.",
          'Google (Gemini) and models hosted via OpenRouter: your assistant chat messages, to produce a reply. Providers of free OpenRouter models may store or train on that text, so do not type personal or confidential details into the chat.',
          'Error reports (Sentry): without phone numbers or IP addresses.',
          'We never sell your data or use it for advertising.',
        ],
      ],
      [
        'Your rights',
        [
          'Download all your data from the "My account" page.',
          'Delete your account there too: your phone number, notifications and assistant chats are removed. Order records stay with the organization as business records, without your number.',
          'Questions: contact the admin.',
        ],
      ],
    ],
  },
}

const TERMS: Record<'bn' | 'en', Doc> = {
  bn: {
    title: 'ব্যবহারের শর্তাবলি',
    draft: 'খসড়া: আইনি পর্যালোচনা ও বিএফএসএ নির্দেশনা যাচাইয়ের আগে চূড়ান্ত নয়।',
    sections: [
      [
        'দাতা রেস্তোরাঁর ঘোষণা',
        [
          'আপনি নিশ্চিত করেন যে খাবার ঘোষিত অবস্থায় (গরম, ঠান্ডা, প্যাকেটজাত ইত্যাদি) তৈরি ও সংরক্ষণ করা হয়েছে।',
          'রান্নার সময়, মেয়াদ ও অ্যালার্জেন সঠিকভাবে দিতে হবে। নিরাপত্তার সময়সীমা পার হলে খাবার দেওয়া যাবে না।',
        ],
      ],
      [
        'গ্রহীতার দায়িত্ব',
        [
          'পিকআপের পর খাবার নিরাপদে বহন, সংরক্ষণ ও বিতরণের দায়িত্ব গ্রহীতার।',
          'পৌঁছানোর সময় অবস্থা যাচাই করুন। সন্দেহ হলে খাবার পরিবেশন করবেন না এবং "অনিরাপদ" চিহ্ন দিন।',
          'রান্না করা খাবার শুধু যাচাইকৃত এনজিও, এতিমখানা ও কমিউনিটি কিচেন নিতে পারে।',
        ],
      ],
      [
        'টাকা ও ফি',
        [
          'খাবার ও যাতায়াতের টাকা দুই পক্ষ সরাসরি (নগদ/বিকাশ) লেনদেন করে। উদ্বৃত্ত শুধু হিসাব রাখে।',
          'বিক্রিত খাবারের পৌঁছানো পরিমাণের মূল্যের উপর একটি প্ল্যাটফর্ম ফি প্রযোজ্য হতে পারে, মাসিক বিলে। দান ও যাতায়াত খরচে কখনো ফি নেই। পাইলটের সময় ফি ০%।',
        ],
      ],
      [
        'বিরোধ ও বাতিল',
        [
          'পৌঁছানো পরিমাণ সম্মত পরিমাণের ৯০%-এর কম হলে বা খাবার অনিরাপদ হলে অ্যাডমিন বিষয়টি দেখবেন।',
          'বারবার পিকআপে না আসা অ্যাডমিনকে জানানো হয় এবং অ্যাকাউন্ট স্থগিত হতে পারে।',
        ],
      ],
      [
        'অন্যান্য',
        [
          'ভুল তথ্য, প্রতারণা বা অপব্যবহারে অ্যাকাউন্ট স্থগিত বা বাতিল হতে পারে।',
          'এই শর্তাবলি বাংলাদেশের আইন অনুযায়ী পরিচালিত।',
        ],
      ],
    ],
  },
  en: {
    title: 'Terms of use',
    draft: 'Draft: not final until legal review and a BFSA guidance check.',
    sections: [
      [
        'Donor declaration (restaurants)',
        [
          'You confirm the food was prepared and stored under the declared conditions (hot-held, chilled, sealed, etc.).',
          'Cooking time, expiry and allergens must be accurate. Food past its safety deadline must not be handed over.',
        ],
      ],
      [
        'Recipient responsibility',
        [
          'After pickup, the recipient is responsible for transporting, storing and serving the food safely.',
          'Check the condition on arrival. If in doubt, do not serve it, and mark it "unsafe".',
          'Cooked meals may only go to verified NGOs, orphanages and community kitchens.',
        ],
      ],
      [
        'Money and fees',
        [
          'Food and transport are paid directly between the two sides (cash/bKash). Udbritto only records amounts.',
          'A platform fee may apply to the value of sold food actually received, invoiced monthly. Donations and transport are never charged. The fee is 0% during the pilot.',
        ],
      ],
      [
        'Disputes and cancellations',
        [
          'If less than 90% of the agreed quantity arrives, or the food is unsafe, an admin reviews the order.',
          'Repeated no-shows are flagged to the admin and may lead to suspension.',
        ],
      ],
      [
        'Other',
        [
          'False information, fraud or misuse may lead to suspension or removal.',
          'These terms are governed by the laws of Bangladesh.',
        ],
      ],
    ],
  },
}

function Page({ docs }: { docs: Record<'bn' | 'en', Doc> }) {
  const { t, i18n } = useTranslation()
  const d = docs[i18n.language === 'en' ? 'en' : 'bn']
  return (
    <article className="space-y-4">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{d.title}</h2>
      <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">{d.draft}</p>
      {d.sections.map(([heading, items]) => (
        <section key={heading} className="space-y-2">
          <h3 className="font-semibold">{heading}</h3>
          <ul className="list-outside list-disc space-y-1 pl-5 text-gray-800">
            {items.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        </section>
      ))}
    </article>
  )
}

export const Privacy = () => <Page docs={PRIVACY} />
export const Terms = () => <Page docs={TERMS} />
