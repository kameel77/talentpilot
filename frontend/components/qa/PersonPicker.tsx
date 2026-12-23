"use client";

import { useTranslations } from "next-intl";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { User } from "@/lib/api";
import { cn } from "@/lib/utils";

interface PersonPickerProps {
    people: User[];
    status: "loading" | "ok" | "error";
    selected: User | null;
    /** True after "change", while the current person is still selected. */
    open: boolean;
    disabled: boolean;
    onSelect: (person: User) => void;
    onOpen: () => void;
    onRetry: () => void;
}

export function PersonPicker({ people, status, selected, open, disabled, onSelect, onOpen, onRetry }: PersonPickerProps) {
    const t = useTranslations("situations");

    if (selected && !open) {
        return (
            <div className="flex items-center justify-between gap-3">
                <p className="min-w-0 truncate text-sm font-semibold text-slate-900">
                    {t("personSelected", { name: selected.full_name })}
                </p>
                <Button variant="ghost" size="sm" className="shrink-0" disabled={disabled} onClick={onOpen}>
                    {t("changePerson")}
                </Button>
            </div>
        );
    }

    return (
        <fieldset disabled={disabled} className="min-w-0 space-y-2">
            <legend className="mb-2 text-sm font-semibold text-slate-900">{t("personLabel")}</legend>
            {status === "loading" ? (
                <Loader2 className="h-5 w-5 animate-spin text-blue-600" />
            ) : status === "error" ? (
                <div role="alert" className="flex flex-wrap items-center gap-3">
                    <p className="text-sm text-rose-700">{t("peopleError")}</p>
                    <Button variant="outline" size="sm" onClick={onRetry}>{t("retry")}</Button>
                </div>
            ) : people.length === 0 ? (
                <p className="text-sm text-slate-500">{t("noPeople")}</p>
            ) : (
                <div className="flex max-h-44 flex-wrap gap-2 overflow-y-auto p-1">
                    {people.map((person) => {
                        const active = selected?.id === person.id;
                        return (
                            <button
                                key={person.id}
                                type="button"
                                aria-pressed={active}
                                autoFocus={active}
                                onClick={() => onSelect(person)}
                                className={cn(
                                    "rounded-xl border bg-white px-3 py-2 text-left text-sm font-medium text-slate-700 cursor-pointer transition-all hover:border-blue-300",
                                    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500",
                                    "disabled:cursor-not-allowed disabled:opacity-50",
                                    active ? "border-blue-500 ring-1 ring-blue-500" : "border-slate-200/70"
                                )}
                            >
                                {person.full_name}
                            </button>
                        );
                    })}
                </div>
            )}
        </fieldset>
    );
}
