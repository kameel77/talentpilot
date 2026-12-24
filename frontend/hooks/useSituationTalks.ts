"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/** Server flag for situation conversations. Any failure reads as "off". */
export function useSituationTalks(): { enabled: boolean; ready: boolean } {
    const [state, setState] = useState({ enabled: false, ready: false });

    useEffect(() => {
        let cancelled = false;
        api.qa
            .getConfig()
            .then((config) => {
                if (!cancelled) setState({ enabled: config.situation_talks_enabled === true, ready: true });
            })
            .catch(() => {
                if (!cancelled) setState({ enabled: false, ready: true });
            });
        return () => {
            cancelled = true;
        };
    }, []);

    return state;
}
