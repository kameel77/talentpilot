"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { ArrowRight, Loader2, MessageCircle, Zap } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SituationStart } from "@/components/qa/SituationStart";
import { api, tokenManager, QAThreadSummary, User } from "@/lib/api";

function threadTime(thread: QAThreadSummary): number {
    const value = thread.updated_at ?? thread.created_at;
    // The API may send UTC timestamps without a zone suffix.
    return new Date(/(Z|[+-]\d{2}:?\d{2})$/.test(value) ? value : `${value}Z`).getTime();
}

function relativeDate(time: number, locale: string): string {
    const startOfDay = (date: Date) => date.setHours(0, 0, 0, 0);
    const days = Math.round((startOfDay(new Date(time)) - startOfDay(new Date())) / 86_400_000);
    return new Intl.RelativeTimeFormat(locale, { numeric: "auto" }).format(days, "day");
}

/** Home page of a participant; each part loads on its own. */
export default function ParticipantHome() {
    const t = useTranslations("situations");
    const tDashboard = useTranslations("dashboard");
    const locale = useLocale();
    const [me] = useState(() => tokenManager.getUser());
    const [lastThread, setLastThread] = useState<QAThreadSummary | null>(null);
    const [people, setPeople] = useState<User[]>([]);
    const [peopleStatus, setPeopleStatus] = useState<"loading" | "ok" | "error">("loading");
    const [hasNoTalents, setHasNoTalents] = useState(false);

    const loadPeople = async () => {
        try {
            const users: User[] = await api.users.list();
            setPeople(users.filter((user) => user.id !== me?.id));
            setPeopleStatus("ok");
        } catch (err) {
            console.error("Failed to load people", err);
            setPeopleStatus("error");
        }
    };

    useEffect(() => {
        const loadLastThread = async () => {
            try {
                const threads = await api.qa.listThreads();
                const newest = threads
                    .filter((thread) => !thread.is_locked)
                    .sort((a, b) => threadTime(b) - threadTime(a))[0];
                setLastThread(newest ?? null);
            } catch (err) {
                console.error("Failed to load conversation threads", err);
            }
        };
        const loadMyTalents = async () => {
            if (!me) return;
            try {
                const talents = await api.talents.getUserTalents(me.id);
                setHasNoTalents(talents.length === 0);
            } catch (err) {
                console.error("Failed to load talents", err);
            }
        };
        void loadLastThread();
        void loadMyTalents();
        void loadPeople();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    const firstName = me?.full_name?.split(" ")[0];

    return (
        <div className="w-full space-y-8">
            <h1 className="text-3xl font-bold font-heading text-slate-900 tracking-tight">
                {firstName ? tDashboard("greeting", { name: firstName }) : tDashboard("greetingFallback")}
            </h1>

            <SituationStart />

            {hasNoTalents && (
                <Link
                    href="/dashboard/my-talents"
                    className="flex items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50/60 p-4 text-sm font-medium text-amber-900 hover:border-amber-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                >
                    {t("addTalentsHint")}
                    <ArrowRight className="h-4 w-4 shrink-0" aria-hidden="true" />
                </Link>
            )}

            {lastThread && (
                <section className="space-y-3">
                    <h2 className="text-lg font-bold font-heading text-slate-900">{t("resume")}</h2>
                    <Link
                        href={`/dashboard/qa?thread=${lastThread.id}`}
                        className="flex items-center gap-3 rounded-2xl border border-slate-200/70 bg-white p-4 shadow-sm transition-all hover:border-blue-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                    >
                        <MessageCircle className="h-5 w-5 shrink-0 text-blue-600" aria-hidden="true" />
                        {/* Never the title: someone else may be looking at the screen. */}
                        <span className="min-w-0 flex-1 text-sm">
                            <span className="font-semibold text-slate-900">
                                {lastThread.context === "team" && lastThread.target_user_name
                                    ? lastThread.target_user_name
                                    : lastThread.kind ? t("selfTitle") : t("generalLink")}
                            </span>
                            <span className="text-slate-500"> · {relativeDate(threadTime(lastThread), locale)}</span>
                        </span>
                        <ArrowRight className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
                    </Link>
                </section>
            )}

            <section className="space-y-3">
                <h2 className="text-lg font-bold font-heading text-slate-900">{t("people")}</h2>
                {peopleStatus === "loading" ? (
                    <Loader2 className="h-5 w-5 animate-spin text-blue-600" />
                ) : peopleStatus === "error" ? (
                    <div role="alert" className="flex flex-wrap items-center gap-3">
                        <p className="text-sm text-rose-700">{t("peopleError")}</p>
                        <Button
                            variant="outline"
                            size="sm"
                            onClick={() => {
                                setPeopleStatus("loading");
                                void loadPeople();
                            }}
                        >
                            {t("retry")}
                        </Button>
                    </div>
                ) : people.length === 0 ? (
                    <p className="text-sm text-slate-500">{t("noPeople")}</p>
                ) : (
                    <ul className="grid gap-3 lg:grid-cols-2">
                        {people.map((person) => (
                            <li key={person.id} className="rounded-2xl border border-slate-200/70 bg-white p-4 shadow-sm">
                                <p id={`person-${person.id}`} className="text-sm font-semibold text-slate-900">{person.full_name}</p>
                                {person.job_title && <p className="text-xs text-slate-500">{person.job_title}</p>}
                                <div className="mt-3 flex flex-wrap gap-2">
                                    <Button size="sm" asChild>
                                        <Link href={`/dashboard/qa?start=relation&person=${person.id}`} aria-describedby={`person-${person.id}`}>
                                            {t("talkAbout")}
                                        </Link>
                                    </Button>
                                    <Button size="sm" variant="outline" asChild>
                                        <Link href={`/dashboard/compare?a=${me?.id}&b=${person.id}`} aria-describedby={`person-${person.id}`}>
                                            {t("compareWith")}
                                        </Link>
                                    </Button>
                                    <Button size="sm" variant="ghost" asChild>
                                        <Link href={`/dashboard/users/${person.id}`} aria-describedby={`person-${person.id}`}>
                                            {t("profile")}
                                        </Link>
                                    </Button>
                                </div>
                            </li>
                        ))}
                    </ul>
                )}
            </section>

            <Link
                href="/dashboard/tips"
                className="inline-flex items-center gap-2 rounded-md text-sm font-bold text-slate-900 hover:gap-3 transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
            >
                <Zap className="h-4 w-4 text-blue-600" aria-hidden="true" />
                {t("todayTip")}
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
        </div>
    );
}
