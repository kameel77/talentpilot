"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { MessageCircle, Sparkles, Users } from "lucide-react";
import { ConversationKind } from "@/lib/api";
import { cn } from "@/lib/utils";

const OPTIONS = [
    { kind: "relation", icon: Users, title: "relationTitle", description: "relationDesc" },
    { kind: "prepare", icon: MessageCircle, title: "prepareTitle", description: "prepareDesc" },
    { kind: "self", icon: Sparkles, title: "selfTitle", description: "selfDesc" },
] as const;

export function SituationStart({
    selected,
    onSelect,
}: {
    selected?: ConversationKind | null;
    /** When absent, each option links to /dashboard/qa?start=<kind>. */
    onSelect?: (kind: ConversationKind) => void;
}) {
    const t = useTranslations("situations");

    return (
        <section className="space-y-3">
            <h2 className="text-xl font-bold font-heading text-slate-900 tracking-tight">{t("heading")}</h2>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                {OPTIONS.map(({ kind, icon: Icon, title, description }) => {
                    const active = selected === kind;
                    const className = cn(
                        "flex items-start gap-3 rounded-2xl border bg-white p-4 text-left shadow-sm transition-all cursor-pointer hover:border-blue-400",
                        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2",
                        "disabled:cursor-not-allowed disabled:opacity-50",
                        active ? "border-blue-500 ring-1 ring-blue-500 bg-blue-50/40" : "border-slate-200/70"
                    );
                    const content = (
                        <>
                            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-blue-50 text-blue-600">
                                <Icon className="h-5 w-5" aria-hidden="true" />
                            </span>
                            <span className="min-w-0">
                                <span className="block text-sm font-semibold text-slate-900">{t(title)}</span>
                                <span className="mt-1 block text-sm text-slate-500">{t(description)}</span>
                            </span>
                        </>
                    );

                    return onSelect ? (
                        <button
                            key={kind}
                            type="button"
                            aria-pressed={active}
                            className={className}
                            onClick={() => onSelect(kind)}
                        >
                            {content}
                        </button>
                    ) : (
                        <Link key={kind} href={`/dashboard/qa?start=${kind}`} className={className}>
                            {content}
                        </Link>
                    );
                })}
            </div>
        </section>
    );
}
