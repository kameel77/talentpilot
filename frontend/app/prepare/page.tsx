import { Metadata } from 'next';
import { NextIntlClientProvider } from 'next-intl';
import PreparationPage from '@/components/prepare/PreparationPage';

interface PreparePageProps {
    searchParams: Promise<{ lang?: string | string[] }>;
}

// The language comes from the invitation link, not from the visitor's cookie.
async function loadMessages(searchParams: PreparePageProps['searchParams']) {
    const locale = (await searchParams).lang === 'en' ? 'en' : 'pl';
    const messages = (await import(`../../messages/${locale}.json`)).default;
    return { locale, prepare: messages.prepare };
}

export async function generateMetadata({ searchParams }: PreparePageProps): Promise<Metadata> {
    const { prepare } = await loadMessages(searchParams);
    return {
        title: `${prepare.pageTitle} | TalentPilot`,
        robots: { index: false, follow: false },
        referrer: 'no-referrer',
    };
}

export default async function PreparePage({ searchParams }: PreparePageProps) {
    const { locale, prepare } = await loadMessages(searchParams);
    return (
        <NextIntlClientProvider locale={locale} messages={{ prepare }}>
            <div lang={locale}>
                <PreparationPage />
            </div>
        </NextIntlClientProvider>
    );
}
