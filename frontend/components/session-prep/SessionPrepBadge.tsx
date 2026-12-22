"use client";

import { useTranslations } from "next-intl";
import { SessionPrepStatus } from "@/lib/api";
import { cn } from "@/lib/utils";

const STATUS_CLASS: Record<SessionPrepStatus, string> = {
    email_failed: "border-rose-200 bg-rose-50 text-rose-700",
    awaiting_report: "border-slate-200 bg-slate-50 text-slate-600",
    check_report: "border-amber-200 bg-amber-50 text-amber-800",
    report_ready: "border-emerald-200 bg-emerald-50 text-emerald-700",
    expired: "border-slate-200 bg-slate-100 text-slate-500",
    revoked: "border-slate-200 bg-slate-100 text-slate-500",
};

export function SessionPrepBadge({ status }: { status: SessionPrepStatus }) {
    const t = useTranslations("sessionPrep");
    return (
        <span className={cn("inline-flex px-2 py-0.5 rounded-full border text-xs font-semibold", STATUS_CLASS[status])}>
            {t(`status.${status}`)}
        </span>
    );
}
