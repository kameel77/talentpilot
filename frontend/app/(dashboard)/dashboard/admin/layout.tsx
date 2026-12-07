"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, tokenManager } from "@/lib/api";

export default function AdminSectionLayout({
    children,
}: {
    children: React.ReactNode;
}) {
    const router = useRouter();
    const [allowed, setAllowed] = useState<boolean | null>(null);

    useEffect(() => {
        let active = true;
        const verify = async () => {
            const cached = tokenManager.getUser();
            if (cached?.is_superadmin === true) {
                if (active) setAllowed(true);
                return;
            }
            try {
                const fresh = await api.auth.getCurrentUser();
                tokenManager.setUser(fresh);
                if (!active) return;
                if (fresh.is_superadmin) {
                    setAllowed(true);
                } else {
                    setAllowed(false);
                    router.replace("/dashboard");
                }
            } catch {
                if (!active) return;
                setAllowed(false);
                router.replace("/dashboard");
            }
        };
        verify();
        return () => {
            active = false;
        };
    }, [router]);

    if (!allowed) {
        return null;
    }

    return <>{children}</>;
}
