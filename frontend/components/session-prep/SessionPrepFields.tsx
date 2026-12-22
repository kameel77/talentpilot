"use client";

import { useEffect, useId, useState } from "react";
import { useTranslations } from "next-intl";
import { api, SessionPrepCreateData } from "@/lib/api";
import { getApiErrorCode } from "@/lib/utils";

export interface SessionPrepValues {
    date: string;
    time: string;
    message: string;
}

export const EMPTY_SESSION_PREP: SessionPrepValues = { date: "", time: "", message: "" };

const MESSAGE_LIMIT = 500;

const ERROR_CODES = [
    "PARTICIPANT_NOT_ELIGIBLE",
    "PARTICIPANT_EMAIL_REQUIRED",
    "SESSION_DATE_INVALID",
    "TIMEZONE_INVALID",
    "MESSAGE_HAS_LINK",
    "COACH_REQUIRED",
    "PREP_NOT_ACTIVE",
    "RESEND_TOO_SOON",
    "SEND_LIMIT",
    "EMAIL_CONFLICT",
] as const;

type SessionPrepErrorCode = (typeof ERROR_CODES)[number] | "GENERIC";

/** Translation key (namespace `sessionPrep`) for a failed API call. */
export function sessionPrepErrorKey(err: unknown): `errors.${SessionPrepErrorCode}` {
    const code = ERROR_CODES.find((known) => known === getApiErrorCode(err));
    return `errors.${code ?? "GENERIC"}`;
}

// Same rule as the backend: mail clients also link bare domains and addresses.
// File names such as "raport.pdf" pass.
const LINK_PATTERN =
    /[hH][tT][tT][pP][sS]?:\/\/|[wW]{3}\.|@|[\p{L}\p{N}_-]{2,}\.(?!(?:[pP][dD][fF]|[dD][oO][cC][xX]?|[xX][lL][sS][xX]?|[pP][pP][tT][xX]?|[jJ][pP][eE]?[gG]|[pP][nN][gG]|[tT][xX][tT])(?![\p{L}\p{N}_]))(?:[a-z]{2,24}|[A-Z]{2,24})(?![\p{L}\p{N}_])|[\p{L}\p{N}_]\.[A-Za-z]{2,24}\//u;

/** Catches the obvious mistakes before anything is created. */
export function validateSessionPrep({ date, time, message }: SessionPrepValues) {
    const at = new Date(`${date}T${time}`).getTime();
    if (!(at > Date.now() && at <= Date.now() + 365 * 24 * 60 * 60 * 1000)) {
        return "errors.SESSION_DATE_INVALID" as const;
    }
    if (LINK_PATTERN.test(message)) return "errors.MESSAGE_HAS_LINK" as const;
    return null;
}

/** API fields built from the form, with the browser's UTC offset valid on the chosen date. */
export function sessionPrepPayload({
    date,
    time,
    message,
}: SessionPrepValues): Omit<SessionPrepCreateData, "participant_id"> {
    const at = new Date(`${date}T${time}`);
    const pad = (value: number) => String(value).padStart(2, "0");
    const offset = -at.getTimezoneOffset();
    const local = `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}T${pad(at.getHours())}:${pad(at.getMinutes())}:00`;
    const suffix = `${offset < 0 ? "-" : "+"}${pad(Math.floor(Math.abs(offset) / 60))}:${pad(Math.abs(offset) % 60)}`;
    return {
        session_at: `${local}${suffix}`,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        message: message.trim() || undefined,
    };
}

/** Date and time in the session's own time zone, so they match the email. */
export function formatSessionAt(iso: string, timeZone: string, locale: string) {
    const at = new Date(iso);
    return {
        date: new Intl.DateTimeFormat(locale, { day: "numeric", month: "long", year: "numeric", timeZone }).format(at),
        time: new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone }).format(at),
    };
}

/** True when the visitor's clock differs from the session's time zone at that moment. */
export function isOtherTimeZone(iso: string, timeZone: string): boolean {
    const inZone = (zone?: string) => new Date(iso).toLocaleString("en-US", { timeZone: zone });
    return inZone(timeZone) !== inZone();
}

/** False until the backend confirms the feature; pass `false` to skip the request. */
export function useSessionPrepEnabled(active: boolean): boolean {
    const [enabled, setEnabled] = useState(false);
    useEffect(() => {
        if (!active) return;
        let cancelled = false;
        api.sessionPreps
            .config()
            .then((config) => {
                if (!cancelled) setEnabled(config.enabled);
            })
            .catch(() => {});
        return () => {
            cancelled = true;
        };
    }, [active]);
    return active && enabled;
}

const INPUT_CLASS =
    "w-full px-4 py-3 rounded-xl border border-slate-200 focus:border-primary focus:ring-2 focus:ring-primary/20 outline-none text-slate-900";

interface SessionPrepFieldsProps {
    value: SessionPrepValues;
    onChange: (value: SessionPrepValues) => void;
}

export function SessionPrepFields({ value, onChange }: SessionPrepFieldsProps) {
    const t = useTranslations("sessionPrep");
    const id = useId();

    return (
        <div className="space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="space-y-1.5">
                    <label htmlFor={`${id}-date`} className="block text-sm font-semibold text-slate-700">
                        {t("dateLabel")}
                    </label>
                    <input
                        id={`${id}-date`}
                        type="date"
                        required
                        value={value.date}
                        onChange={(e) => onChange({ ...value, date: e.target.value })}
                        className={INPUT_CLASS}
                    />
                </div>
                <div className="space-y-1.5">
                    <label htmlFor={`${id}-time`} className="block text-sm font-semibold text-slate-700">
                        {t("timeLabel")}
                    </label>
                    <input
                        id={`${id}-time`}
                        type="time"
                        required
                        value={value.time}
                        onChange={(e) => onChange({ ...value, time: e.target.value })}
                        className={INPUT_CLASS}
                    />
                </div>
            </div>
            <div className="space-y-1.5">
                <label htmlFor={`${id}-message`} className="block text-sm font-semibold text-slate-700">
                    {t("messageLabel")}
                </label>
                <textarea
                    id={`${id}-message`}
                    rows={3}
                    maxLength={MESSAGE_LIMIT}
                    value={value.message}
                    onChange={(e) => onChange({ ...value, message: e.target.value })}
                    className={`${INPUT_CLASS} resize-y`}
                />
                <p className="text-xs text-slate-400 text-right">
                    {t("messageCounter", { count: value.message.length, limit: MESSAGE_LIMIT })}
                </p>
            </div>
        </div>
    );
}
