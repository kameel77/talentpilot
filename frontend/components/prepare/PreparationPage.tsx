"use client";

import { useEffect, useId, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Loader2 } from "lucide-react";
import { api, PrepareData, PrepareError, PrepareReportResult, PrepareTalent } from "@/lib/api";
import { DOMAIN_CSS_KEY, DOMAIN_LABELS, GallupDomain } from "@/lib/gallup-data";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { formatSessionAt, isOtherTimeZone } from "@/components/session-prep/SessionPrepFields";

const MAX_FILE_BYTES = 10 * 1024 * 1024;

type View = { kind: "loading" } | { kind: "dead" } | { kind: "error" } | { kind: "ready"; data: PrepareData };

type UploadError =
    | "REPORT_EXISTS"
    | "FILE_TOO_LARGE"
    | "NOT_A_PDF"
    | "REPORT_UNREADABLE"
    | "UPLOAD_LIMIT"
    | "RATE_LIMITED"
    | "NETWORK"
    | "GENERIC";

// After these the chosen file is useless; otherwise the preview stays so saving can be retried.
const FILE_ERRORS: UploadError[] = ["REPORT_EXISTS", "FILE_TOO_LARGE", "NOT_A_PDF", "REPORT_UNREADABLE"];

function toUploadError(err: unknown): UploadError {
    if (!(err instanceof PrepareError)) return "NETWORK";
    if (err.status === 413) return "FILE_TOO_LARGE";
    switch (err.code) {
        case "REPORT_EXISTS":
        case "NOT_A_PDF":
        case "REPORT_UNREADABLE":
        case "UPLOAD_LIMIT":
            return err.code;
        default:
            return err.status === 429 ? "RATE_LIMITED" : "GENERIC";
    }
}

const isDeadLink = (err: unknown) => err instanceof PrepareError && err.status === 404;

const CARD_CLASS = "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4";

export default function PreparationPage() {
    const t = useTranslations("prepare");
    const locale = useLocale();
    const fileInputId = useId();

    // Read once from the fragment; it stays in the address bar so a refresh works.
    const [token] = useState(() => (typeof window === "undefined" ? "" : window.location.hash.slice(1)));
    const [view, setView] = useState<View>({ kind: "loading" });
    const [attempt, setAttempt] = useState(0);
    const [file, setFile] = useState<File | null>(null);
    const [preview, setPreview] = useState<PrepareReportResult | null>(null);
    const [busy, setBusy] = useState<"reading" | "saving" | null>(null);
    const [uploadError, setUploadError] = useState<UploadError | null>(null);
    const [saved, setSaved] = useState(false);

    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const data = await Promise.resolve(token ? api.prepare.get(token) : null);
                if (!cancelled) setView(data ? { kind: "ready", data } : { kind: "dead" });
            } catch (err) {
                if (!cancelled) setView({ kind: isDeadLink(err) ? "dead" : "error" });
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [token, attempt]);

    const clearSelection = () => {
        setFile(null);
        setPreview(null);
    };

    const handleUploadFailure = async (err: unknown) => {
        if (isDeadLink(err)) {
            setView({ kind: "dead" });
            return;
        }
        const code = toUploadError(err);
        setUploadError(code);
        if (FILE_ERRORS.includes(code)) clearSelection();
        if (code === "REPORT_EXISTS") {
            try {
                setView({ kind: "ready", data: await api.prepare.get(token) });
            } catch (reloadError) {
                setView({ kind: isDeadLink(reloadError) ? "dead" : "error" });
            }
        }
    };

    const handleFile = async (chosen: File) => {
        clearSelection();
        setUploadError(null);
        // The server may cut an oversized upload off before it can answer.
        if (chosen.size > MAX_FILE_BYTES) {
            setUploadError("FILE_TOO_LARGE");
            return;
        }
        setBusy("reading");
        try {
            setPreview(await api.prepare.uploadReport(token, chosen, false));
            setFile(chosen);
        } catch (err) {
            await handleUploadFailure(err);
        } finally {
            setBusy(null);
        }
    };

    const handleConfirm = async () => {
        if (!file || view.kind !== "ready") return;
        setBusy("saving");
        setUploadError(null);
        try {
            const result = await api.prepare.uploadReport(token, file, true);
            setView({
                kind: "ready",
                data: {
                    ...view.data,
                    has_report: true,
                    report_uploaded_at: new Date().toISOString(),
                    top5: result.top5,
                },
            });
            setSaved(true);
            clearSelection();
        } catch (err) {
            await handleUploadFailure(err);
        } finally {
            setBusy(null);
        }
    };

    if (view.kind !== "ready") {
        return (
            <main className="min-h-screen bg-slate-50 px-4 py-12">
                <div className="mx-auto max-w-md text-center" role="status">
                    {view.kind === "loading" && (
                        <div className="flex flex-col items-center gap-3 text-sm text-slate-500">
                            <Loader2 className="h-6 w-6 animate-spin" />
                            {t("loading")}
                        </div>
                    )}
                    {view.kind === "dead" && <p className="text-base text-slate-700">{t("deadLink")}</p>}
                    {view.kind === "error" && (
                        <div className="space-y-4">
                            <p className="text-base text-slate-700">{t("loadError")}</p>
                            <Button
                                onClick={() => {
                                    setView({ kind: "loading" });
                                    setAttempt((value) => value + 1);
                                }}
                            >
                                {t("retry")}
                            </Button>
                        </div>
                    )}
                </div>
            </main>
        );
    }

    const { data } = view;
    const session = formatSessionAt(data.session_at, data.timezone, locale);
    const privacy = <p className="text-xs leading-relaxed text-slate-500">{t("privacy", { coach: data.coach_name })}</p>;

    return (
        <main className="min-h-screen bg-slate-50 px-4 py-6">
            <div className="mx-auto max-w-lg space-y-4 break-words">
                <header className="space-y-1">
                    <h1 className="text-2xl font-bold text-slate-900">
                        {t("greeting", { name: data.participant_first_name })}
                    </h1>
                    <p className="text-base font-semibold text-slate-800">
                        {t("sessionAt", { date: session.date, time: session.time })}
                    </p>
                    {isOtherTimeZone(data.session_at, data.timezone) && (
                        <p className="text-sm text-slate-600">{t("timeZone", { zone: data.timezone })}</p>
                    )}
                    <p className="text-sm text-slate-600">{t("coachLine", { coach: data.coach_name })}</p>
                    {data.coach_certified && <p className="text-xs text-slate-500">{t("coachCertified")}</p>}
                </header>

                <section className={CARD_CLASS}>
                    <h2 className="text-lg font-bold text-slate-800">{t("processTitle")}</h2>
                    <p className="text-sm text-slate-600">{t("processIntro")}</p>
                    <ol className="list-decimal space-y-1 pl-5 text-sm text-slate-600">
                        <li>{t("processStep1")}</li>
                        <li>{t("processStep2")}</li>
                        <li>{t("processStep3")}</li>
                    </ol>
                    <p className="text-sm text-slate-600">{t("voluntary")}</p>
                    {data.message && (
                        <figure className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                            <figcaption className="mb-1 text-xs font-semibold text-slate-500">
                                {t("messageFrom", { coach: data.coach_name })}
                            </figcaption>
                            <blockquote className="whitespace-pre-line text-sm text-slate-700">{data.message}</blockquote>
                        </figure>
                    )}
                </section>

                <section className={CARD_CLASS}>
                    <h2 className="text-lg font-bold text-slate-800">{t("reportTitle")}</h2>

                    {saved && (
                        <p role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
                            {t("saved")}
                        </p>
                    )}
                    {uploadError && (
                        <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700">
                            {t(`errors.${uploadError}`)}
                        </p>
                    )}

                    {data.has_report ? (
                        <p className="text-sm text-slate-600">
                            {data.report_uploaded_at
                                ? t("reportAddedOn", {
                                      date: formatSessionAt(data.report_uploaded_at, data.timezone, locale).date,
                                  })
                                : t("reportAdded")}
                        </p>
                    ) : (
                        <>
                            <details className="rounded-xl border border-slate-200 p-3 text-sm text-slate-600">
                                <summary className="cursor-pointer font-semibold text-slate-700">{t("tipsTitle")}</summary>
                                <ul className="mt-2 list-disc space-y-1 pl-5">
                                    <li>{t("tipTime")}</li>
                                    <li>{t("tipHonest")}</li>
                                    <li>{t("tipAfter")}</li>
                                </ul>
                            </details>

                            {preview && (
                                <div className="space-y-3">
                                    <h3 className="text-base font-semibold text-slate-800">{t("previewTitle")}</h3>
                                    {preview.name_mismatch && (
                                        <p role="alert" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                                            {t("nameMismatch", { name: preview.detected_name ?? "" })}
                                        </p>
                                    )}
                                    <TalentList talents={preview.top5} />
                                </div>
                            )}

                            {privacy}

                            {preview && (
                                <Button onClick={handleConfirm} disabled={busy !== null} className="w-full">
                                    {busy === "saving" && <Loader2 className="h-4 w-4 animate-spin" />}
                                    {busy === "saving" ? t("saving") : t("confirm")}
                                </Button>
                            )}

                            <div>
                                <input
                                    id={fileInputId}
                                    type="file"
                                    accept="application/pdf"
                                    disabled={busy !== null}
                                    onChange={(e) => {
                                        const chosen = e.target.files?.[0];
                                        // Allows choosing the same file again after an error.
                                        e.target.value = "";
                                        if (chosen) handleFile(chosen);
                                    }}
                                    className="peer sr-only"
                                />
                                <label
                                    htmlFor={fileInputId}
                                    className={cn(
                                        "flex h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-xl text-sm font-medium",
                                        "peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2",
                                        "peer-disabled:pointer-events-none peer-disabled:opacity-50",
                                        preview
                                            ? "border border-input bg-background hover:bg-accent"
                                            : "bg-primary text-primary-foreground hover:bg-primary/90"
                                    )}
                                >
                                    {busy === "reading" && <Loader2 className="h-4 w-4 animate-spin" />}
                                    {busy === "reading" ? t("reading") : preview ? t("chooseOther") : t("upload")}
                                </label>
                            </div>
                        </>
                    )}
                </section>

                {data.has_report && data.top5.length > 0 && (
                    <section className={CARD_CLASS}>
                        <h2 className="text-lg font-bold text-slate-800">{t("top5Title")}</h2>
                        <TalentList talents={data.top5} />
                    </section>
                )}

                <footer className="space-y-2">
                    {data.has_report && privacy}
                    <p className="text-xs text-slate-500">
                        {t("linkValidUntil", formatSessionAt(data.expires_at, data.timezone, locale))}
                    </p>
                </footer>
            </div>
        </main>
    );
}

function TalentList({ talents }: { talents: PrepareTalent[] }) {
    const locale = useLocale() === "en" ? "en" : "pl";
    return (
        <ol className="space-y-2">
            {talents.map((talent) => {
                const domain = talent.domain as GallupDomain;
                return (
                    <li
                        key={talent.code}
                        className={cn(
                            "flex items-center gap-3 rounded-xl border px-3 py-2.5",
                            `domain-${DOMAIN_CSS_KEY[domain]}`
                        )}
                    >
                        <span className="text-sm font-bold">{talent.rank}.</span>
                        <span className="min-w-0">
                            <span className="block text-sm font-semibold">{talent.name}</span>
                            <span className="block text-xs">{DOMAIN_LABELS[domain]?.[locale]}</span>
                        </span>
                    </li>
                );
            })}
        </ol>
    );
}
