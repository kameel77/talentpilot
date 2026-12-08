"use client";

import { useTranslations } from "next-intl";
import { AlertTriangle, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ActiveExistingUser } from "@/lib/utils";

interface ExistingMemberPromptProps {
    candidate: ActiveExistingUser;
    loading: boolean;
    onAdd: () => void;
}

/** Inline prompt shown when an email matches an active organization member on 409 ACTIVE_USER_EXISTS. */
export function ExistingMemberPrompt({ candidate, loading, onAdd }: ExistingMemberPromptProps) {
    const t = useTranslations("teams");

    return (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950 space-y-3">
            <div className="flex items-start gap-2.5">
                <AlertTriangle className="h-5 w-5 text-amber-600 shrink-0 mt-0.5" />
                <div className="space-y-1">
                    <p className="font-semibold">{t("activeAccountExistsTitle")}</p>
                    <p className="text-amber-900">
                        {t("activeAccountExistsDesc", {
                            name: candidate.full_name,
                            email: candidate.email,
                        })}
                    </p>
                </div>
            </div>
            <div className="flex justify-end">
                <Button type="button" onClick={onAdd} disabled={loading}>
                    {loading ? (
                        <>
                            <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                            {t("addingExistingMember")}
                        </>
                    ) : (
                        t("addExistingAccountToTeam")
                    )}
                </Button>
            </div>
        </div>
    );
}
