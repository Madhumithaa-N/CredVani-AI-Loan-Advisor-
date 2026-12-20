import React, { useState, useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { Language, VoiceState, ChatMessage, EmploymentType } from '../types';
import { useAuthLanguage } from '../contexts/AuthLanguageContext';
import {
  LANG_BCP47_MAP,
  askLiveGeminiAdvisor,
  getWelcomeResponseForLanguage,
  speakText,
  stopSpeaking,
  AIAdvisorResponse,
} from '../services/aiAdvisor';
import { ApiError } from '../services/api';
import {
  Mic,
  ArrowUp,
  ArrowUpRight,
  Volume2,
  VolumeX,
  AlertCircle,
  CheckCircle2,
  Loader2,
} from 'lucide-react';

interface VoiceAiAdvisorProps {
  currentLanguage?: Language;
  onNavigateSection: (sectionId: string, payload?: any) => void;
  externalTriggerPrompt?: string | null;
}

export const VoiceAiAdvisor: React.FC<VoiceAiAdvisorProps> = ({
  externalTriggerPrompt,
}) => {
  const { t } = useTranslation();
  const { language, supportedLanguages } = useAuthLanguage();

  const [inputText, setInputText] = useState('');
  const [voiceState, setVoiceState] = useState<VoiceState>('idle');
  const [isSpeakingAudio, setIsSpeakingAudio] = useState(false);
  const [transcriptDraft, setTranscriptDraft] = useState('');
  const [voiceErrorNotice, setVoiceErrorNotice] = useState<string | null>(null);
  const [playbackSpeed, setPlaybackSpeed] = useState<number>(0.95);
  const [activeSpeakingMsgId, setActiveSpeakingMsgId] = useState<string | null>(null);
  const [conversationId, setConversationId] = useState<number | null>(null);

  const [messages, setMessages] = useState<ChatMessage[]>(() => {
    const welcomeRes = getWelcomeResponseForLanguage(language);
    return [
      {
        id: 'welcome-1',
        sender: 'ai',
        text: welcomeRes.text,
        spokenAudioText: welcomeRes.vernacularNativeSlang,
        spokenPhoneticSlang: welcomeRes.phoneticColloquialSlang,
        spokenSlangDialect: welcomeRes.dialectLabel,
        language,
        timestamp: new Date(),
      },
    ];
  });

  const recognitionRef = useRef<any>(null);
  const accumulatedTranscriptRef = useRef<string>('');
  const inputRef = useRef<HTMLInputElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const lastSpokenResMap = useRef<Record<string, AIAdvisorResponse>>({});

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, voiceState]);

  useEffect(() => {
    if (externalTriggerPrompt) {
      handleUserQuery(externalTriggerPrompt);
    }
  }, [externalTriggerPrompt]);

  useEffect(() => {
    if (messages.length === 1 && messages[0].sender === 'ai') {
      const welcomeRes = getWelcomeResponseForLanguage(language);
      setMessages([
        {
          id: 'welcome-1',
          sender: 'ai',
          text: welcomeRes.text,
          spokenAudioText: welcomeRes.vernacularNativeSlang,
          spokenPhoneticSlang: welcomeRes.phoneticColloquialSlang,
          spokenSlangDialect: welcomeRes.dialectLabel,
          language,
          timestamp: new Date(),
        },
      ]);
    }
  }, [language]);

  useEffect(() => {
    return () => {
      stopSpeaking();
      if (recognitionRef.current) {
        try {
          recognitionRef.current.abort();
        } catch {
          // ignore
        }
      }
    };
  }, []);

  const currentLangObj =
    supportedLanguages.find((l) => l.code === language) || supportedLanguages[0];

  const displayLangLabel =
    currentLangObj.nativeName.toLowerCase() === currentLangObj.name.toLowerCase()
      ? currentLangObj.nativeName
      : `${currentLangObj.nativeName} (${currentLangObj.name})`;

  const startListening = () => {
    stopSpeaking();
    setIsSpeakingAudio(false);
    setActiveSpeakingMsgId(null);
    setVoiceErrorNotice(null);
    accumulatedTranscriptRef.current = '';
    setTranscriptDraft('');

    const SpeechRecognition =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;

    if (!SpeechRecognition) {
      setVoiceErrorNotice(t('advisorIdleHint'));
      return;
    }

    try {
      const recognition = new SpeechRecognition();
      recognitionRef.current = recognition;
      recognition.continuous = false;
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;
      recognition.lang = LANG_BCP47_MAP[language] || 'en-IN';

      recognition.onstart = () => {
        setVoiceState('listening');
        accumulatedTranscriptRef.current = '';
        setTranscriptDraft('');
      };

      recognition.onresult = (event: any) => {
        let interimText = '';
        let finalText = '';
        for (let i = 0; i < event.results.length; ++i) {
          const res = event.results[i];
          if (res.isFinal) finalText += res[0].transcript + ' ';
          else interimText += res[0].transcript + ' ';
        }
        const currentCombined = (finalText || interimText).trim();
        if (currentCombined) {
          accumulatedTranscriptRef.current = currentCombined;
          setTranscriptDraft(currentCombined);
          setInputText(currentCombined);
        }
      };

      recognition.onerror = () => {
        const captured = accumulatedTranscriptRef.current.trim();
        if (captured) {
          handleUserQuery(captured);
        } else {
          setVoiceErrorNotice(t('advisorIdleHint'));
          setVoiceState('idle');
        }
      };

      recognition.onend = () => {
        const finalCaptured = accumulatedTranscriptRef.current.trim();
        if (finalCaptured) {
          handleUserQuery(finalCaptured);
        } else {
          setVoiceState('idle');
        }
      };

      recognition.start();
    } catch {
      setVoiceErrorNotice(t('advisorIdleHint'));
      setVoiceState('idle');
    }
  };

  const stopListening = () => {
    if (recognitionRef.current) {
      try {
        recognitionRef.current.stop();
      } catch {
        // ignore
      }
    }
    const capturedText = (
      accumulatedTranscriptRef.current ||
      transcriptDraft ||
      inputText
    ).trim();
    if (capturedText) {
      handleUserQuery(capturedText);
    } else {
      setVoiceState('idle');
    }
  };

  const handleUserQuery = async (query: string) => {
    if (!query.trim()) return;

    setVoiceErrorNotice(null);
    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      sender: 'user',
      text: query.trim(),
      language,
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMsg]);
    setInputText('');
    setTranscriptDraft('');
    accumulatedTranscriptRef.current = '';
    setVoiceState('processing');

    try {
      const { conversationId: nextConvId, response: aiResult } =
        await askLiveGeminiAdvisor(query.trim(), language, conversationId);
      setConversationId(nextConvId);

      const msgId = `ai-${Date.now()}`;
      lastSpokenResMap.current[msgId] = aiResult;

      const aiMsg: ChatMessage = {
        id: msgId,
        sender: 'ai',
        text: aiResult.text,
        spokenAudioText: aiResult.vernacularNativeSlang,
        spokenPhoneticSlang: aiResult.phoneticColloquialSlang,
        spokenSlangDialect: aiResult.dialectLabel,
        language,
        timestamp: new Date(),
      };

      setMessages((prev) => [...prev, aiMsg]);
      setVoiceState('speaking');
      setIsSpeakingAudio(true);
      setActiveSpeakingMsgId(msgId);

      speakText(
        aiResult,
        language,
        () => {
          setIsSpeakingAudio(false);
          setActiveSpeakingMsgId(null);
          setVoiceState('idle');
        },
        playbackSpeed
      );
    } catch (err) {
      setVoiceState('idle');
      if (err instanceof ApiError) {
        setVoiceErrorNotice(err.message);
      } else {
        setVoiceErrorNotice(t('errNetwork'));
      }
    }
  };

  const handleReplayAudio = (msg: ChatMessage) => {
    if (isSpeakingAudio && activeSpeakingMsgId === msg.id) {
      stopSpeaking();
      setIsSpeakingAudio(false);
      setActiveSpeakingMsgId(null);
      setVoiceState('idle');
    } else {
      stopSpeaking();
      setIsSpeakingAudio(true);
      setActiveSpeakingMsgId(msg.id);
      setVoiceState('speaking');

      const savedRes = lastSpokenResMap.current[msg.id];
      const audioPayload: AIAdvisorResponse = savedRes || {
        text: msg.text,
        vernacularNativeSlang: msg.spokenAudioText || msg.text,
        phoneticColloquialSlang: msg.spokenPhoneticSlang || msg.text,
        dialectLabel: msg.spokenSlangDialect || currentLangObj.nativeName,
      };

      speakText(
        audioPayload,
        msg.language || language,
        () => {
          setIsSpeakingAudio(false);
          setActiveSpeakingMsgId(null);
          setVoiceState('idle');
        },
        playbackSpeed
      );
    }
  };

  const EMPLOYMENT_PROMPTS: { id: EmploymentType; label: string }[] = [
    { id: 'salaried', label: t('salaried') },
    { id: 'self_employed', label: t('selfEmployed') },
    { id: 'business', label: t('businessOwner') },
    { id: 'freelancer', label: t('freelancer') },
    { id: 'gov_psu', label: t('govPsu') },
    { id: 'farmer', label: t('farmer') },
    { id: 'student', label: t('student') },
    { id: 'retired', label: t('retired') },
    { id: 'homemaker', label: t('homemaker') },
    { id: 'other', label: t('other') },
  ];

  const starterPrompts = [
    t('voicePrompt1'),
    t('voicePrompt2'),
    t('voicePrompt3'),
    t('voicePrompt4'),
  ];

  return (
    <section
      id="ai-advisor"
      className="py-16 sm:py-20 scroll-mt-16 bg-[#F8F9FA] border-b border-slate-200 text-[#111827]"
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-12 items-start">
          {/* Left Editorial Rail: Title + Quick Prompts + Profile Shortcuts */}
          <div className="lg:col-span-4 space-y-7">
            <div>
              <h2 className="font-display text-3xl sm:text-4xl font-semibold text-[#0F2942] tracking-tight leading-[1.15]">
                {t('advisorTitle')}
              </h2>
              <p className="mt-2.5 text-sm text-slate-600 leading-relaxed">
                {t('advisorBadge')}
                <span aria-hidden="true" className="mx-2 text-slate-300">·</span>
                <span className="text-[#0F766E] font-medium">
                  {displayLangLabel}
                </span>
              </p>
            </div>

            {/* Common Questions — clean ruled list */}
            <div>
              <h3 className="text-xs font-semibold text-slate-500 mb-2">
                {t('advisorStarterTitle')}
              </h3>
              <div className="border-t border-slate-200 divide-y divide-slate-200">
                {starterPrompts.map((prompt, idx) => (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => handleUserQuery(prompt)}
                    className="group w-full py-3 text-start flex items-start justify-between gap-3 text-[13px] leading-snug text-slate-700 hover:text-[#0F2942] transition-colors cursor-pointer"
                  >
                    <span className="group-hover:translate-x-0.5 transition-transform">
                      {prompt}
                    </span>
                    <ArrowUpRight className="w-3.5 h-3.5 text-slate-400 group-hover:text-[#0F766E] shrink-0 mt-0.5 transition-colors" />
                  </button>
                ))}
              </div>
            </div>

            {/* Borrower Profile Shortcuts */}
            <div>
              <h3 className="text-xs font-semibold text-slate-500 mb-2.5">
                {t('advisorProfileTitle')}
              </h3>
              <div className="flex flex-wrap gap-x-4 gap-y-2">
                {EMPLOYMENT_PROMPTS.map((emp) => (
                  <button
                    key={emp.id}
                    type="button"
                    onClick={() => handleUserQuery(`${emp.label}: ${t('voicePrompt2')}`)}
                    className="text-xs text-slate-600 hover:text-[#0F2942] underline decoration-slate-300 underline-offset-4 hover:decoration-[#0F2942] transition-colors cursor-pointer font-medium"
                  >
                    {emp.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Right Consultation Desk */}
          <div className="lg:col-span-8 rounded-xl bg-white border border-slate-200 shadow-xs overflow-hidden flex flex-col">
            {/* Subtle Header Bar */}
            <div className="px-5 sm:px-6 py-3 border-b border-slate-100 flex items-center justify-between gap-3 text-xs">
              <div className="flex items-center gap-2 text-slate-600 font-medium">
                {voiceState === 'listening' && (
                  <span className="inline-flex items-center gap-1.5 text-red-700 font-semibold">
                    <Mic className="w-3.5 h-3.5" />
                    <span>{t('advisorListening')}</span>
                  </span>
                )}
                {voiceState === 'processing' && (
                  <span className="inline-flex items-center gap-1.5 text-[#0F2942] font-semibold">
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>{t('advisorAnalyzing')}</span>
                  </span>
                )}
                {voiceState === 'speaking' && (
                  <span className="inline-flex items-center gap-1.5 text-[#B45309] font-semibold">
                    <Volume2 className="w-3.5 h-3.5" />
                    <span>{t('advisorSpeaking')}</span>
                  </span>
                )}
                {voiceState === 'idle' && (
                  <span className="inline-flex items-center gap-2">
                    <span className="w-1.5 h-1.5 rounded-full bg-[#0F766E]" aria-hidden="true" />
                    <span>{t('advisorReady')}</span>
                  </span>
                )}
              </div>

              <div
                className="inline-flex items-center gap-1 text-xs"
                role="group"
                aria-label="Audio playback speed"
              >
                {[
                  { value: 0.85, label: '0.85×' },
                  { value: 0.95, label: '1×' },
                  { value: 1.15, label: '1.15×' },
                ].map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setPlaybackSpeed(opt.value)}
                    className={`px-2 py-1 rounded tabular-nums transition-colors cursor-pointer ${
                      playbackSpeed === opt.value
                        ? 'bg-slate-100 text-[#0F2942] font-semibold'
                        : 'text-slate-500 hover:text-[#0F2942]'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Conversation Stream */}
            <div className="px-5 sm:px-6 py-6 min-h-[290px] max-h-[420px] overflow-y-auto space-y-6">
              {voiceErrorNotice && (
                <div className="px-3.5 py-2.5 rounded-lg bg-amber-50 border border-amber-200 flex items-start justify-between gap-2 text-xs text-amber-900">
                  <div className="flex items-start gap-2">
                    <AlertCircle className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
                    <span>{voiceErrorNotice}</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setVoiceErrorNotice(null)}
                    className="text-amber-800 hover:text-amber-950 font-semibold ms-2 cursor-pointer"
                    aria-label="Dismiss"
                  >
                    ✕
                  </button>
                </div>
              )}

              {messages.map((msg) => {
                const isAiSpeakingThis =
                  isSpeakingAudio && activeSpeakingMsgId === msg.id;

                if (msg.sender === 'user') {
                  return (
                    <div key={msg.id} className="flex justify-end">
                      <div className="max-w-[85%] sm:max-w-[78%] rounded-2xl rounded-br-sm bg-[#0F2942] text-white px-4 py-2.5 text-sm leading-relaxed">
                        <div className="whitespace-pre-line">{msg.text}</div>
                      </div>
                    </div>
                  );
                }

                return (
                  <div key={msg.id} className="flex items-start gap-3.5 max-w-[92%]">
                    <div
                      className="w-8 h-8 rounded-full bg-[#0F2942]/8 text-[#0F2942] text-xs font-semibold flex items-center justify-center shrink-0 mt-0.5 select-none"
                      aria-hidden="true"
                    >
                      CV
                    </div>

                    <div className="min-w-0 flex-1">
                      <div className="flex items-baseline gap-2 mb-1">
                        <span className="text-xs font-semibold text-[#0F2942]">
                          CredVani
                        </span>
                        {msg.spokenSlangDialect &&
                          msg.spokenSlangDialect !== 'English (English)' && (
                            <span className="text-[11px] text-slate-400">
                              {msg.spokenSlangDialect}
                            </span>
                          )}
                      </div>

                      <div className="text-[15px] text-slate-800 leading-relaxed whitespace-pre-line">
                        {msg.text}
                      </div>

                      <button
                        type="button"
                        onClick={() => handleReplayAudio(msg)}
                        className={`mt-2.5 inline-flex items-center gap-1.5 text-xs font-medium transition-colors cursor-pointer ${
                          isAiSpeakingThis
                            ? 'text-amber-700'
                            : 'text-[#0F766E] hover:text-[#0F2942]'
                        }`}
                      >
                        {isAiSpeakingThis ? (
                          <>
                            <VolumeX className="w-3.5 h-3.5" />
                            <span>{t('advisorStopBtn')}</span>
                          </>
                        ) : (
                          <>
                            <Volume2 className="w-3.5 h-3.5" />
                            <span>{t('advisorListenBtn')}</span>
                          </>
                        )}
                      </button>
                    </div>
                  </div>
                );
              })}
              <div ref={messagesEndRef} />
            </div>

            {/* Active Listening Strip */}
            {voiceState === 'listening' && (
              <div className="mx-5 sm:mx-6 mb-4 p-3 rounded-lg bg-red-50 border border-red-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <div className="w-7 h-7 rounded-full bg-red-700 flex items-center justify-center text-white shrink-0">
                    <Mic className="w-3.5 h-3.5" />
                  </div>
                  <div>
                    <div className="text-xs font-semibold text-red-800">
                      {t('advisorListening')}
                    </div>
                    {transcriptDraft && (
                      <div className="text-xs text-slate-700 italic mt-0.5">
                        “{transcriptDraft}”
                      </div>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={stopListening}
                  className="px-3 py-1.5 rounded-md bg-red-700 hover:bg-red-800 text-white text-xs font-semibold cursor-pointer inline-flex items-center gap-1.5 self-start sm:self-auto"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  <span>{t('advisorStopBtn')}</span>
                </button>
              </div>
            )}

            {/* Unified Composer Bar */}
            <div className="px-5 sm:px-6 pb-5 pt-2">
              <div className="flex items-center gap-1.5 rounded-xl bg-white border border-slate-300 px-3 py-1.5 focus-within:border-[#0F2942] focus-within:ring-2 focus-within:ring-[#0F2942]/10 transition-shadow">
                <input
                  ref={inputRef}
                  type="text"
                  value={inputText}
                  onChange={(e) => setInputText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      handleUserQuery(inputText);
                    }
                  }}
                  placeholder={t('advisorPlaceholder')}
                  className="flex-1 min-w-0 py-1.5 bg-transparent text-sm text-[#111827] placeholder:text-slate-400 focus:outline-none"
                />

                <button
                  type="button"
                  onClick={voiceState === 'listening' ? stopListening : startListening}
                  className={`p-2 rounded-lg transition-colors cursor-pointer shrink-0 ${
                    voiceState === 'listening'
                      ? 'bg-red-700 text-white'
                      : 'text-slate-500 hover:text-[#0F2942] hover:bg-slate-100'
                  }`}
                  aria-label="Voice Input"
                >
                  <Mic className="w-4 h-4" />
                </button>

                <button
                  type="button"
                  onClick={() => handleUserQuery(inputText)}
                  disabled={!inputText.trim() || voiceState === 'processing'}
                  className="w-8 h-8 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] disabled:bg-slate-200 disabled:text-slate-400 text-white transition-colors cursor-pointer shrink-0 flex items-center justify-center"
                  aria-label="Send Query"
                >
                  <ArrowUp className="w-4 h-4" />
                </button>
              </div>

              <div className="mt-2 px-1 flex items-center justify-between text-xs text-slate-400">
                <span>{t('advisorIdleHint')}</span>
                <span className="hidden sm:inline">{t('advisorSendHint')}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};
