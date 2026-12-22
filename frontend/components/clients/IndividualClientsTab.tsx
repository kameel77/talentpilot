"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { Loader2, UserRound, Copy, Check, Plus } from "lucide-react";
import { api, tokenManager, User, Team, SessionPrepStatus } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { SessionPrepBadge } from "@/components/session-prep/SessionPrepBadge";
import { isPlaceholderEmail } from "@/lib/utils";
import { setFirstStepFlag } from "@/lib/firstSteps";

interface ClientOrg {
    id: number;
    name: string;
}

interface IndividualClientsTabProps {
    filter?: string;
    /** Bump to reload the list (e.g. after the add-client flow created someone). */
    reloadKey?: number;
    /** Opens the add-client flow; rendered as the empty-state CTA. */
    onAddClient?: () => void;
}

export default function IndividualClientsTab({ filter = "", reloadKey = 0, onAddClient }: IndividualClientsTabProps) {
    const t = useTranslations("clients");
    const me = tokenManager.getUser();

    const [individuals, setIndividuals] = useState<User[]>([]);
    const [loading, setLoading] = useState(true);
    const [prepStatuses, setPrepStatuses] = useState<Record<number, SessionPrepStatus>>({});
    const [clientOrgs, setClientOrgs] = useState<ClientOrg[]>([]);

    // Pin modal state
    const [pinTarget, setPinTarget] = useState<User | null>(null);
    const [selectedOrgId, setSelectedOrgId] = useState<number | "new" | "">("");
    const [newOrgName, setNewOrgName] = useState("");
    const [teams, setTeams] = useState<Team[]>([]);
    const [selectedTeamId, setSelectedTeamId] = useState<number | "">("");
    const [pinning, setPinning] = useState(false);
    const [error, setError] = useState("");
    const [copiedLinkId, setCopiedLinkId] = useState<number | null>(null);

    const load = useCallback(async (showSpinner = true) => {
        if (!me) return;
        if (showSpinner) setLoading(true);
        // Not awaited: the labels are optional and must never break the client list.
        if (me.role === "coach") {
            api.sessionPreps
                .config()
                .then(async ({ enabled }) => (enabled ? api.sessionPreps.list() : []))
                .then((preps) =>
                    setPrepStatuses(Object.fromEntries(preps.map((p) => [p.participant_id, p.status])))
                )
                .catch(() => {});
        }
        try {
            const [users, orgs] = await Promise.all([
                api.users.list(undefined, me.organization_id),
                api.auth.getMyOrganizations(),
            ]);
            setIndividuals((users as User[]).filter((u) => u.id !== me.id && u.role === "user"));
            setClientOrgs(orgs);
        } finally {
            setLoading(false);
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useEffect(() => { load(); }, [load]);

    // Silent reload when the host signals new data (no spinner flash).
    useEffect(() => {
        if (reloadKey > 0) load(false);
    }, [reloadKey, load]);

    // Load teams whenever an existing org is selected in the modal
    useEffect(() => {
        setSelectedTeamId("");
        if (typeof selectedOrgId === "number") {
            api.teams.list(selectedOrgId).then((ts) =>
                setTeams(ts.filter((team) => team.organization_id === selectedOrgId))
            );
        } else {
            setTeams([]);
        }
    }, [selectedOrgId]);

    const openPinModal = (u: User) => {
        setPinTarget(u);
        setSelectedOrgId("");
        setNewOrgName("");
        setSelectedTeamId("");
        setError("");
    };

    const closePinModal = () => {
        setPinTarget(null);
        setSelectedOrgId("");
        setNewOrgName("");
        setSelectedTeamId("");
        setError("");
    };

    const handleCopyProfileLink = (u: User) => {
        const tokenOrSlug = u.public_slug || u.public_token;
        if (!tokenOrSlug) return;
        const url = `${window.location.origin}/aboutme/${tokenOrSlug}`;
        navigator.clipboard.writeText(url);
        setFirstStepFlag("link_copied");
        setCopiedLinkId(u.id);
        setTimeout(() => setCopiedLinkId((prev) => (prev === u.id ? null : prev)), 2500);
    };

    const handlePin = async () => {
        if (!pinTarget) return;
        setPinning(true);
        setError("");
        try {
            let orgId: number;
            if (selectedOrgId === "new") {
                const org = await api.organizations.create({ name: newOrgName });
                setClientOrgs((prev) => [...prev, { id: org.id, name: org.name }]);
                setSelectedOrgId(org.id);
                setNewOrgName("");
                orgId = org.id;
            } else if (typeof selectedOrgId === "number") {
                orgId = selectedOrgId;
            } else {
                setPinning(false);
                return;
            }
            await api.invitations.moveOrganization(pinTarget.id, {
                organization_id: orgId,
                team_id: typeof selectedTeamId === "number" ? selectedTeamId : undefined,
            });
            closePinModal();
            await load();
        } catch {
            setError(t("error"));
        } finally {
            setPinning(false);
        }
    };

    if (loading) {
        return (
            <div className="flex justify-center py-12">
                <Loader2 className="h-6 w-6 animate-spin text-slate-400" />
            </div>
        );
    }

    if (individuals.length === 0) {
        return (
            <div className="rounded-3xl border border-dashed border-slate-300 bg-slate-50/50 p-12 text-center">
                <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-white shadow-sm">
                    <UserRound className="h-7 w-7 text-slate-400" />
                </div>
                <p className="text-slate-600 text-sm max-w-sm mx-auto">{t("empty")}</p>
                {onAddClient && (
                    <Button onClick={onAddClient} className="mt-6">
                        <Plus className="h-4 w-4 mr-2" />
                        {t("emptyCta")}
                    </Button>
                )}
            </div>
        );
    }

    const query = filter.trim().toLowerCase();
    const visibleIndividuals = query
        ? individuals.filter((u) =>
            u.full_name.toLowerCase().includes(query) ||
            (!isPlaceholderEmail(u.email) && u.email.toLowerCase().includes(query))
        )
        : individuals;

    if (visibleIndividuals.length === 0) {
        return <p className="text-slate-500 text-sm py-8 text-center">{t("noResults")}</p>;
    }

    return (
        <div className="space-y-3">
            {visibleIndividuals.map((u) => {
                const hasPublicLink = Boolean(u.public_slug || u.public_token);
                return (
                    <Link
                        key={u.id}
                        href={`/dashboard/users/${u.id}`}
                        className="bg-white rounded-xl border border-slate-200 p-4 flex items-center justify-between gap-4 hover:border-slate-300 hover:shadow-sm transition-shadow"
                    >
                        <div className="flex items-center gap-3 min-w-0">
                            <div className="h-10 w-10 rounded-full bg-slate-100 flex items-center justify-center shrink-0">
                                <UserRound className="h-5 w-5 text-slate-500" />
                            </div>
                            <div className="min-w-0">
                                <p className="font-semibold text-slate-800 truncate">{u.full_name}</p>
                                {!isPlaceholderEmail(u.email) && (
                                    <p className="text-xs text-slate-500 truncate">{u.email}</p>
                                )}
                                {prepStatuses[u.id] && <SessionPrepBadge status={prepStatuses[u.id]} />}
                            </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                            {hasPublicLink && (
                                <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={(e) => {
                                        e.preventDefault();
                                        e.stopPropagation();
                                        handleCopyProfileLink(u);
                                    }}
                                >
                                    {copiedLinkId === u.id ? (
                                        <>
                                            <Check className="w-4 h-4 text-emerald-600" /> {t("copiedLink")}
                                        </>
                                    ) : (
                                        <>
                                            <Copy className="w-4 h-4" /> {t("copyProfileLink")}
                                        </>
                                    )}
                                </Button>
                            )}
                            <Button
                                variant="outline"
                                size="sm"
                                onClick={(e) => {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    openPinModal(u);
                                }}
                            >
                                {t("pin")}
                            </Button>
                        </div>
                    </Link>
                );
            })}

            {pinTarget && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
                    <div className="w-full max-w-md rounded-2xl bg-white p-6 space-y-4 shadow-xl">
                        <h3 className="text-lg font-bold text-slate-900">
                            {t("pinTitle", { name: pinTarget.full_name })}
                        </h3>
                        <div className="space-y-2">
                            <label className="block text-sm font-semibold text-slate-700">{t("pinExisting")}</label>
                            <select
                                value={selectedOrgId}
                                onChange={(e) =>
                                    setSelectedOrgId(e.target.value === "new" ? "new" : e.target.value ? Number(e.target.value) : "")
                                }
                                className="w-full px-3 py-2.5 rounded-xl border border-slate-200 text-sm"
                            >
                                <option value="">—</option>
                                {clientOrgs.map((o) => (
                                    <option key={o.id} value={o.id}>{o.name}</option>
                                ))}
                                <option value="new">{t("pinNew")}</option>
                            </select>
                        </div>
                        {selectedOrgId === "new" && (
                            <input
                                type="text" placeholder={t("pinNewName")}
                                value={newOrgName} onChange={(e) => setNewOrgName(e.target.value)}
                                className="w-full px-3 py-2.5 rounded-xl border border-slate-200 text-sm"
                            />
                        )}
                        {typeof selectedOrgId === "number" && teams.length > 0 && (
                            <div className="space-y-2">
                                <label className="block text-sm font-semibold text-slate-700">{t("pinTeam")}</label>
                                <select
                                    value={selectedTeamId}
                                    onChange={(e) => setSelectedTeamId(e.target.value ? Number(e.target.value) : "")}
                                    className="w-full px-3 py-2.5 rounded-xl border border-slate-200 text-sm"
                                >
                                    <option value="">{t("pinNoTeam")}</option>
                                    {teams.map((tm) => (
                                        <option key={tm.id} value={tm.id}>{tm.name}</option>
                                    ))}
                                </select>
                            </div>
                        )}
                        {error && <p className="text-sm text-rose-600">{error}</p>}
                        <div className="flex justify-end gap-2 pt-2">
                            <Button variant="outline" onClick={closePinModal}>{t("cancel")}</Button>
                            <Button
                                onClick={handlePin}
                                disabled={pinning || selectedOrgId === "" || (selectedOrgId === "new" && !newOrgName)}
                            >
                                {pinning ? t("pinning") : t("pinConfirm")}
                            </Button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
