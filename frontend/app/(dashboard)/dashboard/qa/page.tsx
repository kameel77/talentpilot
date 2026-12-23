"use client";

import { useState, useEffect, useRef, type MouseEvent } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { isAxiosError } from "axios";
import { MessageCircle, Sparkles, Users, Loader2, Send, Plus, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { api, tokenManager, QAAnswer, QAThreadSummary, User, UserTalentResponse } from "@/lib/api";
import { getLocaleFromCookie } from "@/lib/locale";
import { ChatBubble, ContextCard, TeamMemberCard } from "@/components/qa/QAComponents";
import { getRenderer } from "@/components/qa/QARenderers";
import { cn } from "@/lib/utils";

interface ChatMessage {
    role: "user" | "assistant";
    content: string;
    answer?: QAAnswer;
    answer_raw?: string;
    render_mode?: string;
    query_id?: number;
    answer_id?: number;
    feedback_sent?: boolean;
    streaming?: boolean;
}

export default function QACopilotPage() {
    const t = useTranslations("qa");
    const locale = useLocale();
    const isCoach = tokenManager.getUser()?.role === 'coach';

    const quickPrompts = [
        t("prompt1"),
        t("prompt2"),
        t("prompt3"),
        t("prompt4"),
    ];

    const [context, setContext] = useState<"self" | "team">("self");
    const [question, setQuestion] = useState("");
    const [isLoading, setIsLoading] = useState(false);
    const [isSending, setIsSending] = useState(false);
    const [isLoadingThread, setIsLoadingThread] = useState(false);
    const [messages, setMessages] = useState<ChatMessage[]>([]);
    const [threads, setThreads] = useState<QAThreadSummary[]>([]);
    const [activeThreadId, setActiveThreadId] = useState<number | null>(null);
    const [myTalents, setMyTalents] = useState<string[]>([]);
    const [teamMembers, setTeamMembers] = useState<User[]>([]);
    const [selectedMember, setSelectedMember] = useState<User | null>(null);
    const [teamNames, setTeamNames] = useState<string[]>([]);
    const threadSelectSeqRef = useRef(0);
    const loadingThreadIdRef = useRef<number | null>(null);

    const refreshThreads = async () => {
        try {
            const list = await api.qa.listThreads();
            setThreads(list);
        } catch (err) {
            console.error("Failed to load conversation threads", err);
        }
    };

    useEffect(() => {
        const loadInitialData = async () => {
            try {
                const user = api.tokenManager.getUser();
                const names: string[] = [];
                if (user) {
                    const firstName = user.full_name.split(" ")[0];
                    if (firstName) names.push(firstName);
                    const talents = await api.talents.getUserTalents(user.id);
                    setMyTalents(talents.map((t: UserTalentResponse) => t.talent.translation.name));
                }
                const members = await api.users.list();
                setTeamMembers(members.filter((m: User) => m.id !== api.tokenManager.getUser()?.id));

                members.forEach((m: User) => {
                    const firstName = m.full_name.split(" ")[0];
                    if (firstName && !names.includes(firstName)) {
                        names.push(firstName);
                    }
                });
                setTeamNames(names);

                await refreshThreads();
            } catch (err) {
                console.error("Failed to load initial data", err);
            }
        };
        loadInitialData();
    }, []);

    const handleNewThread = () => {
        if (isSending) return;
        threadSelectSeqRef.current += 1;
        loadingThreadIdRef.current = null;
        setIsLoadingThread(false);
        setActiveThreadId(null);
        setMessages([]);
        setQuestion("");
    };

    const handleContextSwitch = (nextContext: "self" | "team") => {
        if (isSending || context === nextContext) return;
        threadSelectSeqRef.current += 1;
        loadingThreadIdRef.current = null;
        setIsLoadingThread(false);
        setContext(nextContext);
        if (activeThreadId !== null) {
            setActiveThreadId(null);
            setMessages([]);
        }
        if (nextContext === "self") {
            setSelectedMember(null);
        }
    };

    const handleSelectMember = (member: User) => {
        if (isSending) return;
        if (selectedMember?.id !== member.id) {
            threadSelectSeqRef.current += 1;
            loadingThreadIdRef.current = null;
            setIsLoadingThread(false);
            if (activeThreadId !== null) {
                setActiveThreadId(null);
                setMessages([]);
            }
        }
        setSelectedMember(member);
    };

    const handleSelectThread = async (threadSummary: QAThreadSummary) => {
        if (isSending) return;
        const seq = ++threadSelectSeqRef.current;
        loadingThreadIdRef.current = threadSummary.id;
        setIsLoadingThread(true);
        try {
            const detail = await api.qa.getThread(threadSummary.id);
            if (seq !== threadSelectSeqRef.current) return;
            setActiveThreadId(detail.id);
            setContext(detail.context);

            if (detail.context === "team" && detail.target_user_id) {
                const matched = teamMembers.find((m) => m.id === detail.target_user_id);
                if (matched) {
                    setSelectedMember(matched);
                } else {
                    const currentUser = api.tokenManager.getUser();
                    setSelectedMember({
                        id: detail.target_user_id,
                        email: "",
                        full_name: detail.target_user_name ?? t("selectPerson"),
                        role: "user",
                        is_active: true,
                        is_ghost: false,
                        organization_id: currentUser?.organization_id ?? 0,
                        created_at: detail.created_at,
                    });
                }
            } else {
                setSelectedMember(null);
            }

            const prefix = detail.context === "self"
                ? t("answerPrefixSelf")
                : t("answerPrefixTeam", { name: detail.target_user_name ?? "" });

            setMessages(
                detail.messages.map((m) => {
                    if (m.role === "user") {
                        return { role: "user", content: m.content };
                    }
                    return {
                        role: "assistant",
                        content: prefix,
                        answer: m.answer ?? { talent: "", competency: "", actions: [], fallback: false },
                        answer_raw: m.content,
                        render_mode: m.render_mode || "structured",
                        query_id: m.query_id ?? undefined,
                        answer_id: m.answer_id ?? undefined,
                        feedback_sent: m.feedback_sent,
                    };
                })
            );
        } catch (err) {
            if (seq !== threadSelectSeqRef.current) return;
            console.error("Failed to load thread", err);
            if (isAxiosError(err) && err.response?.status === 404) {
                if (activeThreadId === threadSummary.id) {
                    setActiveThreadId(null);
                    setMessages([]);
                }
                void refreshThreads();
                alert(t("threadDeletedReset"));
            } else {
                alert(t("threadLoadError"));
            }
        } finally {
            if (seq === threadSelectSeqRef.current) {
                loadingThreadIdRef.current = null;
                setIsLoadingThread(false);
            }
        }
    };

    const handleDeleteThread = async (threadId: number, e: MouseEvent) => {
        e.stopPropagation();
        if (isSending) return;
        if (loadingThreadIdRef.current === threadId) {
            threadSelectSeqRef.current += 1;
            loadingThreadIdRef.current = null;
            setIsLoadingThread(false);
        }
        try {
            await api.qa.deleteThread(threadId);
            setThreads((prev) => prev.filter((item) => item.id !== threadId));
            if (activeThreadId === threadId) {
                setActiveThreadId(null);
                setMessages([]);
            }
        } catch (err) {
            console.error("Failed to delete thread", err);
            alert(t("threadDeleteError"));
        }
    };

    const handleSend = async () => {
        if (!question.trim() || isSending || isLoadingThread || (context === "team" && !selectedMember)) return;

        const currentMsg = question;
        setQuestion("");
        setIsLoading(true);
        setIsSending(true);

        const newMessages: ChatMessage[] = [
            ...messages,
            { role: "user", content: currentMsg }
        ];
        setMessages(newMessages);

        const payload = {
            context,
            question: currentMsg,
            target_user_id: context === "team" ? selectedMember?.id : undefined,
            language: getLocaleFromCookie(),
            thread_id: activeThreadId ?? undefined,
        };

        const assistantPrefix = context === "self"
            ? t("answerPrefixSelf")
            : t("answerPrefixTeam", { name: selectedMember?.full_name ?? "" });

        const setAssistantMessage = (msg: ChatMessage) => setMessages([...newMessages, msg]);

        const applyFinalResponse = (res: {
            query_id: number; answer_id: number; thread_id?: number | null; answer: QAAnswer;
            answer_raw?: string; render_mode?: string;
        }) => {
            setActiveThreadId(res.thread_id ?? null);
            setAssistantMessage({
                role: "assistant",
                content: assistantPrefix,
                answer: res.answer,
                answer_raw: res.answer_raw || "",
                render_mode: res.render_mode || "structured",
                query_id: res.query_id,
                answer_id: res.answer_id
            });
            void refreshThreads();
        };

        let streamedText = "";

        try {
            await api.qa.queryStream(payload, {
                onMeta: (meta) => {
                    if (meta.thread_id) {
                        setActiveThreadId(meta.thread_id);
                    }
                },
                onDelta: (text) => {
                    streamedText += text;
                    setIsLoading(false); // hide spinner as soon as tokens flow
                    setAssistantMessage({
                        role: "assistant",
                        content: assistantPrefix,
                        answer: { talent: "", competency: "", actions: [], fallback: false },
                        answer_raw: streamedText,
                        render_mode: "freeform",
                        streaming: true
                    });
                },
                onDone: applyFinalResponse
            });
        } catch (streamErr) {
            if (
                activeThreadId !== null
                && streamErr instanceof Error
                && streamErr.message.includes("404")
            ) {
                setActiveThreadId(null);
                setMessages(messages);
                setQuestion(currentMsg);
                void refreshThreads();
                alert(t("threadDeletedReset"));
                return;
            }
            console.warn("Streaming failed, falling back to non-streaming", streamErr);
            try {
                // Fallback: classic non-streaming request
                const res = await api.qa.query(payload);
                applyFinalResponse(res);
            } catch (err) {
                console.error("Failed to fetch answer", err);
                if (
                    activeThreadId !== null
                    && isAxiosError(err)
                    && err.response?.status === 404
                ) {
                    setActiveThreadId(null);
                    setMessages(messages);
                    setQuestion(currentMsg);
                    void refreshThreads();
                    alert(t("threadDeletedReset"));
                } else {
                    alert(t("errorGeneric"));
                }
            }
        } finally {
            setIsLoading(false);
            setIsSending(false);
        }
    };

    const handleFeedback = async (msgIndex: number, isEffective: boolean, rating?: number) => {
        const msg = messages[msgIndex];
        if (!msg.query_id || !msg.answer_id) return;

        try {
            await api.qa.submitFeedback({
                query_id: msg.query_id,
                answer_id: msg.answer_id,
                is_effective: isEffective,
                rating: rating
            });

            const updatedMessages = [...messages];
            updatedMessages[msgIndex] = { ...msg, feedback_sent: true };
            setMessages(updatedMessages);
        } catch (err) {
            console.error("Failed to submit feedback", err);
        }
    };

    return (
        <div className="w-full space-y-8">
            <header className="flex flex-wrap items-center justify-between gap-4">
                <div>
                    <h1 className="text-3xl font-bold font-heading text-slate-900 tracking-tight">{t("title")}</h1>
                    <p className="mt-1 text-slate-500 font-medium">
                        {isCoach ? t("subtitleCoach") : t("subtitle")}
                    </p>
                </div>
                <Button variant="outline" onClick={handleNewThread} disabled={isSending} className="gap-2">
                    <Plus className="h-4 w-4" />
                    {t("newThread")}
                </Button>
            </header>

            <section className="grid gap-6 lg:grid-cols-2">
                <ContextCard
                    icon={<Sparkles className="h-5 w-5" />}
                    title={t("contextSelfTitle")}
                    description={t("contextSelfDesc")}
                    highlight={t("contextSelfHighlight")}
                    active={context === "self"}
                    onClick={() => handleContextSwitch("self")}
                />
                <ContextCard
                    icon={<Users className="h-5 w-5" />}
                    title={t("contextTeamTitle")}
                    description={t("contextTeamDesc")}
                    highlight={t("contextTeamHighlight")}
                    active={context === "team"}
                    onClick={() => handleContextSwitch("team")}
                />
            </section>

            <section className="grid gap-6 xl:grid-cols-[2fr_1fr]">
                <Card className="border-slate-200/70 shadow-sm flex flex-col min-h-[600px]">
                    <CardHeader className="flex flex-row items-center justify-between border-b bg-slate-50/50 py-4">
                        <div>
                            <CardTitle className="text-lg">{t("history")}</CardTitle>
                            <CardDescription>
                                {context === "self"
                                    ? t("chatDescSelf")
                                    : t("chatDescTeam", { name: selectedMember?.full_name ?? t("selectPerson") })}
                            </CardDescription>
                        </div>
                        <div className="flex items-center gap-2">
                            {activeThreadId !== null && (
                                <Badge variant="outline" className="border-blue-200 text-blue-700 bg-blue-50/60">
                                    {t("activeThreadBadge", { id: activeThreadId })}
                                </Badge>
                            )}
                            <Badge variant="secondary" className="bg-blue-50 text-blue-700">MVP v1</Badge>
                        </div>
                    </CardHeader>
                    <CardContent className="flex-1 overflow-y-auto p-6 space-y-6">
                        {isLoadingThread ? (
                            <div className="flex items-center justify-center h-full">
                                <Loader2 className="h-6 w-6 animate-spin text-blue-600" />
                            </div>
                        ) : messages.length === 0 ? (
                            <div className="flex flex-col items-center justify-center h-full text-center space-y-4 opacity-60">
                                <MessageCircle className="h-12 w-12 text-blue-200" />
                                <p className="text-slate-500 max-w-xs">
                                    {t("noHistory")}
                                </p>
                            </div>
                        ) : null}

                        {!isLoadingThread && messages.map((msg, idx) => {
                            const Renderer = getRenderer(msg.render_mode || "structured");
                            return (
                                <div key={idx} className="space-y-4">
                                    <ChatBubble
                                        variant={msg.role}
                                        title={msg.role === "user" ? t("you") : "Copilot"}
                                        message={msg.content}
                                    >
                                        {msg.answer && (
                                            <>
                                                <Renderer
                                                    answer={msg.answer}
                                                    answerRaw={msg.answer_raw || ""}
                                                    teamNames={teamNames}
                                                />

                                                {!msg.feedback_sent && !msg.streaming && msg.query_id && msg.answer_id && (
                                                    <div className="mt-6 rounded-2xl border border-slate-200/80 bg-slate-50 p-4">
                                                        <div className="flex items-center justify-between">
                                                            <div>
                                                                <p className="text-sm font-semibold text-slate-900">{t("feedbackQuestion")}</p>
                                                                <p className="text-xs text-slate-500">{t("feedbackHint")}</p>
                                                            </div>
                                                            <div className="flex gap-2">
                                                                <Button variant="outline" size="sm" onClick={() => handleFeedback(idx, false)}>{t("notHelpful")}</Button>
                                                                <Button size="sm" onClick={() => handleFeedback(idx, true)}>{t("helpful")}</Button>
                                                            </div>
                                                        </div>
                                                    </div>
                                                )}
                                            </>
                                        )}
                                    </ChatBubble>
                                </div>
                            );
                        })}

                        {isLoading && (
                            <div className="flex justify-start">
                                <div className="bg-white border border-slate-200/70 p-4 rounded-2xl shadow-sm flex items-center gap-3">
                                    <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
                                    <span className="text-sm text-slate-500">{t("sending")}</span>
                                </div>
                            </div>
                        )}
                    </CardContent>

                    <div className="p-6 border-t bg-slate-50/30">
                        <div className="mb-4 flex flex-wrap gap-2">
                            {quickPrompts.map((prompt) => (
                                <Badge
                                    key={prompt}
                                    variant="outline"
                                    className="border-slate-200 text-slate-600 cursor-pointer hover:bg-white"
                                    onClick={() => setQuestion(prompt)}
                                >
                                    {prompt}
                                </Badge>
                            ))}
                        </div>

                        <div className="relative">
                            <Textarea
                                placeholder={context === "self"
                                    ? t("placeholder")
                                    : t("placeholderTeam", { name: selectedMember?.full_name ?? t("team") })}
                                className="min-h-[100px] pr-12 rounded-2xl shadow-sm border-slate-200 focus:ring-blue-500"
                                value={question}
                                onChange={(e) => setQuestion(e.target.value)}
                                onKeyDown={(e) => {
                                    if (e.key === "Enter" && !e.shiftKey) {
                                        e.preventDefault();
                                        handleSend();
                                    }
                                }}
                            />
                            <Button
                                size="icon"
                                className="absolute bottom-3 right-3 h-8 w-8 rounded-full"
                                disabled={isSending || isLoadingThread || !question.trim() || (context === "team" && !selectedMember)}
                                onClick={handleSend}
                            >
                                <Send className="h-4 w-4" />
                            </Button>
                        </div>
                    </div>
                </Card>

                <div className="space-y-6">
                    <Card className="border-slate-200/70 shadow-sm">
                        <CardHeader className="flex flex-row items-center justify-between gap-2 pb-3">
                            <div>
                                <CardTitle className="text-lg">{t("threadsTitle")}</CardTitle>
                                <CardDescription>{t("threadsDesc")}</CardDescription>
                            </div>
                            <Button
                                variant="ghost"
                                size="sm"
                                aria-label={t("newThread")}
                                onClick={handleNewThread}
                                disabled={isSending}
                            >
                                <Plus className="h-4 w-4" />
                            </Button>
                        </CardHeader>
                        <CardContent className="space-y-2 max-h-[300px] overflow-y-auto pr-2">
                            {threads.length === 0 ? (
                                <p className="text-sm text-slate-500 italic">{t("noThreads")}</p>
                            ) : (
                                threads.map((thread) => {
                                    const isActive = activeThreadId === thread.id;
                                    return (
                                        <div
                                            key={thread.id}
                                            className={cn(
                                                "group flex items-start justify-between gap-2 rounded-xl border p-3 transition-all",
                                                !thread.is_locked && "hover:border-blue-300",
                                                isActive
                                                    ? "border-blue-500 bg-blue-50/40 ring-1 ring-blue-500"
                                                    : "border-slate-200/70 bg-white"
                                            )}
                                        >
                                            {thread.is_locked ? (
                                                <div className="min-w-0 flex-1">
                                                    <p className="truncate text-sm font-medium text-slate-500">
                                                        {t("lockedThread")}
                                                    </p>
                                                    <p className="mt-1 text-xs text-slate-500">{t("lockedThreadHint")}</p>
                                                    <p className="mt-1 text-xs text-slate-500">
                                                        {new Date(thread.updated_at ?? thread.created_at).toLocaleDateString(locale)}
                                                    </p>
                                                </div>
                                            ) : (
                                                <button
                                                    type="button"
                                                    onClick={() => handleSelectThread(thread)}
                                                    disabled={isSending}
                                                    className="min-w-0 flex-1 text-left cursor-pointer rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                                                >
                                                    <p className="truncate text-sm font-medium text-slate-900">
                                                        {thread.title}
                                                    </p>
                                                    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                                                        <Badge variant="secondary" className="text-[10px] px-1.5 py-0">
                                                            {thread.context === "team"
                                                                ? (thread.target_user_name ?? t("teamBadge"))
                                                                : t("aboutMe")}
                                                        </Badge>
                                                        <span>{t("messagesCount", { count: thread.message_count })}</span>
                                                    </div>
                                                </button>
                                            )}
                                            <Button
                                                variant="ghost"
                                                size="icon"
                                                disabled={isSending}
                                                className="h-7 w-7 shrink-0 text-slate-400 hover:text-red-600"
                                                aria-label={t("deleteThread")}
                                                onClick={(e) => handleDeleteThread(thread.id, e)}
                                            >
                                                <Trash2 className="h-3.5 w-3.5" />
                                            </Button>
                                        </div>
                                    );
                                })
                            )}
                        </CardContent>
                    </Card>

                    <Card className="border-slate-200/70 shadow-sm">
                        <CardHeader>
                            <CardTitle className="text-lg">{t("talentContext")}</CardTitle>
                            <CardDescription>{t("talentContextDesc")}</CardDescription>
                        </CardHeader>
                        <CardContent className="flex flex-wrap gap-2">
                            {myTalents.length > 0 ? myTalents.map((talent) => (
                                <Badge key={talent} className="bg-slate-900 text-white">
                                    {talent}
                                </Badge>
                            )) : (
                                <p className="text-sm text-slate-500 italic">{t("noTalents")}</p>
                            )}
                        </CardContent>
                    </Card>

                    {context === "team" && (
                        <Card className="border-slate-200/70 shadow-sm">
                            <CardHeader>
                                <CardTitle className="text-lg">{t("contextTeamTitle")}</CardTitle>
                                <CardDescription>{t("selectPersonDesc")}</CardDescription>
                            </CardHeader>
                            <CardContent className="space-y-4 max-h-[400px] overflow-y-auto pr-2">
                                {teamMembers.map((member) => (
                                    <TeamMemberCard
                                        key={member.id}
                                        name={member.full_name}
                                        role={member.job_title || "Team Member"}
                                        talents={[]} // For now talents are not easily visible in list
                                        selected={selectedMember?.id === member.id}
                                        onClick={() => handleSelectMember(member)}
                                    />
                                ))}
                                {teamMembers.length === 0 && <p className="text-sm text-slate-500">{t("noMembers")}</p>}
                            </CardContent>
                        </Card>
                    )}

                    {messages.some(m => m.answer?.fallback) && (
                        <Card className="border-amber-200 bg-amber-50/60 shadow-sm animate-in fade-in zoom-in-95">
                            <CardHeader>
                                <CardTitle className="text-lg">{t("fallbackTitle")}</CardTitle>
                                <CardDescription>
                                    {t("fallbackDesc")}
                                </CardDescription>
                            </CardHeader>
                            <CardContent>
                                <Button variant="outline" className="w-full" asChild>
                                    <Link href="/dashboard/my-talents">{t("addTalents")}</Link>
                                </Button>
                            </CardContent>
                        </Card>
                    )}
                </div>
            </section>
        </div>
    );
}
