"use client";

import { useEffect, useId, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Loader2 } from "lucide-react";
import { api, SessionPrep, tokenManager } from "@/lib/api";
import { isPlaceholderEmail } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { CopyPrepLinkButton } from "@/components/clients/add-client/shared";
import { SessionPrepBadge } from "./SessionPrepBadge";
import {
    EMPTY_SESSION_PREP,
    formatSessionAt,
    SessionPrepFields,
    sessionPrepErrorKey,
    sessionPrepPayload,
    useSessionPrepEnabled,
    validateSessionPrep,
} from "./SessionPrepFields";

interface SessionPrepCardProps {
    participant: { id: number; email: string; role: string; organization_id?: number };
    /** Reloads the status after the coach imports talents on the page. */
    hasTalents: boolean;
    onEmailSaved: (email: string) => void;
}

/** True when the participant belongs to no team of the coach's own organization. */
async function isOutsideTeams(participantId: number, organizationId: number): Promise<boolean> {
    const teams = (await api.teams.list(organizationId)).filter((team) => team.organization_id === organizationId);
    const members: { id: number }[][] = await Promise.all(
        teams.map((team) => api.users.list(team.id, organizationId))
    );
    return !members.some((list) => list.some((member) => member.id === participantId));
}

export function SessionPrepCard({ participant, hasTalents, onEmailSaved }: SessionPrepCardProps) {
    const t = useTranslations("sessionPrep");
    const locale = useLocale();
    const emailId = useId();

    const me = tokenManager.getUser();
    const candidate =
        me?.role === "coach" && participant.role === "user" && participant.organization_id === me.organization_id;
    const enabled = useSessionPrepEnabled(candidate);

    const [eligible, setEligible] = useState(false);
    // `undefined` while loading, `null` when the participant has no invitation yet.
    const [prep, setPrep] = useState<SessionPrep | null | undefined>(undefined);
    const [link, setLink] = useState<string | null>(null);
    const [values, setValues] = useState(EMPTY_SESSION_PREP);
    const [email, setEmail] = useState("");
    const [busy, setBusy] = useState(false);
    const [confirmingRevoke, setConfirmingRevoke] = useState(false);
    const [error, setError] = useState("");

    const organizationId = participant.organization_id;

    useEffect(() => {
        if (!enabled || organizationId === undefined) return;
        let cancelled = false;
        (async () => {
            try {
                if (!(await isOutsideTeams(participant.id, organizationId))) return;
                const preps = await api.sessionPreps.list();
                if (cancelled) return;
                setPrep(preps.find((item) => item.participant_id === participant.id) ?? null);
                setEligible(true);
            } catch (err) {
                // The card is optional; the profile page must keep working without it.
                console.error("Failed to load session preparation", err);
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [enabled, organizationId, participant.id, hasTalents]);

    if (!enabled || !eligible || prep === undefined) return null;

    const needsEmail = isPlaceholderEmail(participant.email);
    const active = prep && !prep.revoked_at && new Date(prep.expires_at) > new Date() ? prep : null;

    const run = async (action: () => Promise<void>) => {
        setBusy(true);
        setError("");
        try {
            await action();
        } catch (err) {
            setError(t(sessionPrepErrorKey(err)));
        } finally {
            setBusy(false);
        }
    };

    const invite = (e: React.FormEvent) => {
        e.preventDefault();
        const invalid = validateSessionPrep(values);
        if (invalid) {
            setError(t(invalid));
            return;
        }
        run(async () => {
            if (needsEmail) {
                await api.users.update(participant.id, { email: email.trim() });
                onEmailSaved(email.trim());
            }
            const created = await api.sessionPreps.create({
                participant_id: participant.id,
                ...sessionPrepPayload(values),
            });
            setPrep(created);
            setLink(created.link);
            setValues(EMPTY_SESSION_PREP);
        });
    };

    const session = prep ? formatSessionAt(prep.session_at, prep.timezone, locale) : null;

    return (
        <Card className="p-6 border-slate-200/60 shadow-sm space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-title">{t("cardTitle")}</h2>
                {prep && <SessionPrepBadge status={prep.status} />}
            </div>

            {session && <p className="text-sm text-slate-600">{t("sessionAt", session)}</p>}

            {prep?.status === "check_report" && (
                <div className="space-y-2 rounded-xl border border-amber-200 bg-amber-50 p-3">
                    <p className="text-sm text-amber-900">{t("checkReportHint")}</p>
                    <Button
                        size="sm"
                        disabled={busy}
                        onClick={() => run(async () => setPrep(await api.sessionPreps.confirmReport(prep.id)))}
                    >
                        {t("confirmReport")}
                    </Button>
                </div>
            )}

            {prep?.revoked_at && prep.has_report && <p className="text-sm text-slate-600">{t("status.revoked")}</p>}

            {active && (
                <>
                    {active.email_status === "failed" && (
                        <p className="text-sm text-rose-600">{t(link ? "mailFailedCopy" : "mailFailed")}</p>
                    )}
                    <div className="flex flex-wrap gap-2">
                        <Button
                            variant="outline"
                            size="sm"
                            disabled={busy}
                            onClick={() =>
                                run(async () => {
                                    const resent = await api.sessionPreps.resend(active.id);
                                    setPrep(resent);
                                    setLink(resent.link);
                                })
                            }
                        >
                            {busy && <Loader2 className="h-4 w-4 animate-spin" />}
                            {t("resend")}
                        </Button>
                        {link && <CopyPrepLinkButton link={link} />}
                        {!confirmingRevoke && (
                            <Button variant="ghost" size="sm" disabled={busy} onClick={() => setConfirmingRevoke(true)}>
                                {t("revoke")}
                            </Button>
                        )}
                    </div>
                    {confirmingRevoke && (
                        <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 space-y-2">
                            <p className="text-sm text-amber-900">{t("revokeConfirm")}</p>
                            <div className="flex flex-wrap gap-2">
                                <Button
                                    variant="destructive"
                                    size="sm"
                                    disabled={busy}
                                    onClick={() =>
                                        run(async () => {
                                            await api.sessionPreps.revoke(active.id);
                                            setPrep({
                                                ...active,
                                                status: active.has_report ? active.status : "revoked",
                                                revoked_at: new Date().toISOString(),
                                            });
                                            setLink(null);
                                            setConfirmingRevoke(false);
                                        })
                                    }
                                >
                                    {t("revoke")}
                                </Button>
                                <Button variant="outline" size="sm" disabled={busy} onClick={() => setConfirmingRevoke(false)}>
                                    {t("cancel")}
                                </Button>
                            </div>
                        </div>
                    )}
                </>
            )}

            {!active && (
                <form onSubmit={invite} className="space-y-3">
                    <p className="text-sm text-slate-600">{t("cardDescription")}</p>
                    {needsEmail && (
                        <div className="space-y-1.5">
                            <Label htmlFor={emailId}>{t("emailLabel")}</Label>
                            <Input
                                id={emailId}
                                type="email"
                                required
                                value={email}
                                onChange={(e) => setEmail(e.target.value)}
                            />
                        </div>
                    )}
                    <SessionPrepFields value={values} onChange={setValues} />
                    <Button type="submit" disabled={busy}>
                        {busy && <Loader2 className="h-4 w-4 animate-spin" />}
                        {t("send")}
                    </Button>
                </form>
            )}

            {error && (
                <p role="alert" className="text-sm text-rose-600">
                    {error}
                </p>
            )}
        </Card>
    );
}
