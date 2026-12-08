"use client";

import { Share2, Upload, UserPlus } from "lucide-react";
import { Button } from "@/components/ui/button";

const PRIVILEGED_TEAM_ROLES = new Set(["coach", "admin", "manager"]);

export function isPrivilegedTeamRole(role?: string | null): boolean {
    return typeof role === "string" && PRIVILEGED_TEAM_ROLES.has(role);
}

interface TeamHeaderActionsProps {
    userRole?: string | null;
    onOpenPresentationModal: () => void;
    onTriggerPdfImport: () => void;
    onOpenAddMember: () => void;
    labels: {
        presentationLink: string;
        importPdf: string;
        addMember: string;
    };
}

export function TeamHeaderActions({
    userRole,
    onOpenPresentationModal,
    onTriggerPdfImport,
    onOpenAddMember,
    labels,
}: TeamHeaderActionsProps) {
    if (!isPrivilegedTeamRole(userRole)) {
        return null;
    }

    return (
        <>
            <Button
                variant="secondary"
                onClick={onOpenPresentationModal}
                className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white shadow-sm hover:bg-slate-50"
            >
                <Share2 className="h-4 w-4 text-slate-600" />
                {labels.presentationLink}
            </Button>
            <Button
                variant="secondary"
                onClick={onTriggerPdfImport}
                className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white shadow-sm"
            >
                <Upload className="h-4 w-4" />
                {labels.importPdf}
            </Button>
            <Button
                onClick={onOpenAddMember}
                className="inline-flex items-center gap-2 rounded-xl bg-primary text-white shadow-sm"
            >
                <UserPlus className="h-4 w-4" />
                {labels.addMember}
            </Button>
        </>
    );
}
