import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  X,
  Eye,
  EyeOff,
  ShieldCheck,
  Lock,
  Mail,
  Phone,
  User,
  Globe,
  AlertCircle,
  CheckCircle2,
  KeyRound,
} from 'lucide-react';
import { useAuthLanguage } from '../contexts/AuthLanguageContext';
import { Language } from '../types';
import {
  ApiError,
  forgotPassword,
  mapErrorCodeToI18nKey,
  resetPassword,
} from '../services/api';

export const AuthModal: React.FC = () => {
  const { t } = useTranslation();
  const {
    language,
    supportedLanguages,
    authModalOpen,
    authModalTab,
    pendingOtpNotice,
    pendingIdentifier,
    setAuthModalTab,
    closeAuthModal,
    signIn,
    signUp,
    submitOtp,
    setLanguage,
  } = useAuthLanguage();

  // Shared UI states
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Login fields
  const [loginIdent, setLoginIdent] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(true);
  const [showLoginPw, setShowLoginPw] = useState(false);

  // Signup fields
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [mobile, setMobile] = useState('');
  const [signupPassword, setSignupPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [prefLang, setPrefLang] = useState<Language>(language);
  const [consent, setConsent] = useState(false);
  const [showSignupPw, setShowSignupPw] = useState(false);

  // OTP fields
  const [otpIdent, setOtpIdent] = useState('');
  const [otpCode, setOtpCode] = useState('');

  // Forgot & Reset fields
  const [forgotIdent, setForgotIdent] = useState('');
  const [resetToken, setResetToken] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newConfirmPassword, setNewConfirmPassword] = useState('');

  useEffect(() => {
    setPrefLang(language);
  }, [language]);

  useEffect(() => {
    if (pendingIdentifier) {
      setOtpIdent(pendingIdentifier);
    }
    if (pendingOtpNotice) {
      setInfoMsg(pendingOtpNotice);
    }
  }, [pendingIdentifier, pendingOtpNotice]);

  useEffect(() => {
    setErrorMsg(null);
  }, [authModalTab, authModalOpen]);

  if (!authModalOpen) return null;

  const translateApiError = (err: unknown): string => {
    if (err instanceof ApiError) {
      const key = mapErrorCodeToI18nKey(err.code);
      return t(key);
    }
    return t('errNetwork');
  };

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setInfoMsg(null);
    if (!loginIdent.trim() || !loginPassword) {
      setErrorMsg(t('errInvalidCredentials'));
      return;
    }
    setSubmitting(true);
    try {
      await signIn(loginIdent.trim(), loginPassword, rememberMe);
    } catch (err) {
      setErrorMsg(translateApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleSignupSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setInfoMsg(null);

    const cleanEmail = email.trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      setErrorMsg(t('errInvalidEmail'));
      return;
    }
    let digits = mobile.replace(/\D/g, '');
    if (digits.startsWith('91') && digits.length === 12) digits = digits.slice(2);
    if (!/^[6-9]\d{9}$/.test(digits)) {
      setErrorMsg(t('errInvalidMobile'));
      return;
    }
    if (signupPassword.length < 8 || !/[A-Za-z]/.test(signupPassword) || !/\d/.test(signupPassword)) {
      setErrorMsg(t('errWeakPassword'));
      return;
    }
    if (signupPassword !== confirmPassword) {
      setErrorMsg(t('errPasswordMismatch'));
      return;
    }
    if (!consent) {
      setErrorMsg(t('errConsentRequired'));
      return;
    }

    setSubmitting(true);
    try {
      await signUp({
        full_name: fullName.trim(),
        email: cleanEmail,
        mobile_number: digits,
        password: signupPassword,
        confirm_password: confirmPassword,
        preferred_language: prefLang,
        consent_accepted: consent,
      });
      setInfoMsg(t('msgAccountCreated'));
    } catch (err) {
      setErrorMsg(translateApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleOtpSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setSubmitting(true);
    try {
      await submitOtp(otpIdent.trim(), otpCode.trim());
    } catch (err) {
      setErrorMsg(translateApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleForgotSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setInfoMsg(null);
    setSubmitting(true);
    try {
      const res = await forgotPassword(forgotIdent.trim());
      if (res.reset_token_preview) {
        setResetToken(res.reset_token_preview);
        setInfoMsg(`${res.message} (${res.reset_token_preview})`);
      } else {
        setInfoMsg(res.message);
      }
      setAuthModalTab('reset');
    } catch (err) {
      setErrorMsg(translateApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleResetSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    if (newPassword.length < 8 || !/[A-Za-z]/.test(newPassword) || !/\d/.test(newPassword)) {
      setErrorMsg(t('errWeakPassword'));
      return;
    }
    if (newPassword !== newConfirmPassword) {
      setErrorMsg(t('errPasswordMismatch'));
      return;
    }
    setSubmitting(true);
    try {
      await resetPassword({
        token: resetToken.trim(),
        new_password: newPassword,
        confirm_password: newConfirmPassword,
      });
      setInfoMsg(t('msgResetSuccess'));
      setAuthModalTab('login');
    } catch (err) {
      setErrorMsg(translateApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const inputBase =
    'w-full rounded-lg bg-white border border-slate-300 focus:border-[#0F2942] focus:ring-2 focus:ring-[#0F2942]/10 text-sm text-[#111827] placeholder:text-slate-400 focus:outline-none transition-colors';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
    >
      <div className="relative w-full max-w-lg max-h-[92vh] overflow-y-auto rounded-xl bg-white border border-slate-200 p-5 sm:p-7 text-[#111827] shadow-xl">
        {/* Top bar */}
        <div className="flex items-start justify-between gap-3 pb-4 border-b border-slate-200">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-slate-100 border border-slate-200 flex items-center justify-center shrink-0">
              <ShieldCheck className="w-5 h-5 text-[#0F2942]" />
            </div>
            <div>
              <h2 className="font-display text-xl font-semibold text-[#0F2942] tracking-tight">
                {authModalTab === 'login' && t('authLoginTitle')}
                {authModalTab === 'signup' && t('authSignupTitle')}
                {authModalTab === 'otp' && t('authOtpTitle')}
                {authModalTab === 'forgot' && t('authForgotTitle')}
                {authModalTab === 'reset' && t('authResetTitle')}
              </h2>
              <p className="text-xs text-slate-600 mt-0.5">
                {authModalTab === 'login' && t('authLoginSubtitle')}
                {authModalTab === 'signup' && t('authSignupSubtitle')}
                {authModalTab === 'otp' && t('authOtpSubtitle')}
                {authModalTab === 'forgot' && t('authForgotSubtitle')}
                {authModalTab === 'reset' && t('authForgotSubtitle')}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={closeAuthModal}
            className="p-1.5 rounded-lg text-slate-400 hover:text-[#111827] hover:bg-slate-100 transition-colors cursor-pointer"
            aria-label={t('compareModalClose')}
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Language Quick Switcher inside Auth */}
        <div className="mt-4 flex items-center justify-between gap-2 bg-[#F8F9FA] border border-slate-200 rounded-lg px-3 py-2">
          <div className="flex items-center gap-1.5 text-xs text-slate-600">
            <Globe className="w-3.5 h-3.5 text-slate-500" />
            <span>{t('authPreferredLangLabel')}</span>
          </div>
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value as Language)}
            className="bg-white border border-slate-300 rounded-md px-2.5 py-1 text-xs text-[#111827] focus:outline-none focus:border-[#0F2942] cursor-pointer"
          >
            {supportedLanguages.map((l) => (
              <option key={l.code} value={l.code}>
                {l.nativeName} ({l.name})
              </option>
            ))}
          </select>
        </div>

        {/* Error & Info Banners */}
        {errorMsg && (
          <div className="mt-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-[#B91C1C] flex items-start gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{errorMsg}</span>
          </div>
        )}
        {infoMsg && (
          <div className="mt-3 p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-[#047857] flex items-start gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
            <span className="break-all">{infoMsg}</span>
          </div>
        )}

        {/* LOGIN FORM */}
        {authModalTab === 'login' && (
          <form onSubmit={handleLoginSubmit} className="mt-5 space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                {t('authIdentifierLabel')}
              </label>
              <div className="relative">
                <Mail className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  required
                  value={loginIdent}
                  onChange={(e) => setLoginIdent(e.target.value)}
                  placeholder={t('authIdentifierPlaceholder')}
                  className={`${inputBase} pl-10 pr-4 py-2.5`}
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                {t('authPasswordLabel')}
              </label>
              <div className="relative">
                <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  type={showLoginPw ? 'text' : 'password'}
                  required
                  value={loginPassword}
                  onChange={(e) => setLoginPassword(e.target.value)}
                  placeholder={t('authPasswordPlaceholder')}
                  className={`${inputBase} pl-10 pr-10 py-2.5`}
                />
                <button
                  type="button"
                  onClick={() => setShowLoginPw(!showLoginPw)}
                  aria-label={showLoginPw ? t('authHidePassword') : t('authShowPassword')}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-[#111827] cursor-pointer"
                >
                  {showLoginPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

            <div className="flex items-center justify-between text-xs">
              <label className="inline-flex items-center gap-2 text-slate-600 cursor-pointer">
                <input
                  type="checkbox"
                  checked={rememberMe}
                  onChange={(e) => setRememberMe(e.target.checked)}
                  className="rounded accent-[#0F2942]"
                />
                <span>{t('authRememberMe')}</span>
              </label>
              <button
                type="button"
                onClick={() => setAuthModalTab('forgot')}
                className="text-[#0F766E] hover:text-[#0F2942] font-medium cursor-pointer"
              >
                {t('authForgotLink')}
              </button>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2.5 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white font-semibold text-sm transition-colors cursor-pointer disabled:opacity-50"
            >
              {t('authLoginBtn')}
            </button>

            <div className="pt-4 border-t border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
              <button
                type="button"
                onClick={() => setAuthModalTab('signup')}
                className="text-[#0F2942] hover:text-[#0F766E] font-semibold cursor-pointer"
              >
                {t('authCreateAccountLink')}
              </button>
              <button
                type="button"
                onClick={closeAuthModal}
                className="text-slate-500 hover:text-[#111827] cursor-pointer"
              >
                {t('authGuestContinue')}
              </button>
            </div>
          </form>
        )}

        {/* SIGNUP FORM */}
        {authModalTab === 'signup' && (
          <form onSubmit={handleSignupSubmit} className="mt-5 space-y-3.5">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                {t('authFullNameLabel')}
              </label>
              <div className="relative">
                <User className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder={t('authFullNamePlaceholder')}
                  className={`${inputBase} pl-10 pr-4 py-2`}
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1.5">
                  {t('authEmailLabel')}
                </label>
                <div className="relative">
                  <Mail className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder={t('authEmailPlaceholder')}
                    className={`${inputBase} pl-9 pr-3 py-2`}
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1.5">
                  {t('authMobileLabel')}
                </label>
                <div className="relative">
                  <Phone className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="tel"
                    required
                    value={mobile}
                    onChange={(e) => setMobile(e.target.value)}
                    placeholder={t('authMobilePlaceholder')}
                    className={`${inputBase} pl-9 pr-3 py-2`}
                  />
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1.5">
                  {t('authPasswordLabel')}
                </label>
                <div className="relative">
                  <input
                    type={showSignupPw ? 'text' : 'password'}
                    required
                    value={signupPassword}
                    onChange={(e) => setSignupPassword(e.target.value)}
                    placeholder={t('authPasswordPlaceholder')}
                    className={`${inputBase} pl-3 pr-9 py-2`}
                  />
                  <button
                    type="button"
                    onClick={() => setShowSignupPw(!showSignupPw)}
                    aria-label={showSignupPw ? t('authHidePassword') : t('authShowPassword')}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-[#111827] cursor-pointer"
                  >
                    {showSignupPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1.5">
                  {t('authConfirmPasswordLabel')}
                </label>
                <input
                  type={showSignupPw ? 'text' : 'password'}
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder={t('authConfirmPasswordPlaceholder')}
                  className={`${inputBase} px-3 py-2`}
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                {t('authPreferredLangLabel')}
              </label>
              <select
                value={prefLang}
                onChange={(e) => setPrefLang(e.target.value as Language)}
                className={`${inputBase} px-3 py-2`}
              >
                {supportedLanguages.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.nativeName} — {l.name}
                  </option>
                ))}
              </select>
            </div>

            <label className="flex items-start gap-2 text-xs text-slate-600 cursor-pointer pt-1">
              <input
                type="checkbox"
                checked={consent}
                onChange={(e) => setConsent(e.target.checked)}
                className="mt-0.5 rounded accent-[#0F2942]"
              />
              <span>{t('authConsentText')}</span>
            </label>

            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2.5 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white font-semibold text-sm transition-colors cursor-pointer disabled:opacity-50"
            >
              {t('authSignupBtn')}
            </button>

            <div className="pt-4 border-t border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
              <button
                type="button"
                onClick={() => setAuthModalTab('login')}
                className="text-[#0F2942] hover:text-[#0F766E] font-semibold cursor-pointer"
              >
                {t('authAlreadyAccountLink')}
              </button>
              <button
                type="button"
                onClick={closeAuthModal}
                className="text-slate-500 hover:text-[#111827] cursor-pointer"
              >
                {t('authGuestContinue')}
              </button>
            </div>
          </form>
        )}

        {/* OTP VERIFICATION FORM */}
        {authModalTab === 'otp' && (
          <form onSubmit={handleOtpSubmit} className="mt-5 space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                {t('authIdentifierLabel')}
              </label>
              <input
                type="text"
                required
                value={otpIdent}
                onChange={(e) => setOtpIdent(e.target.value)}
                placeholder={t('authIdentifierPlaceholder')}
                className={`${inputBase} px-3.5 py-2.5`}
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                {t('authOtpCodeLabel')}
              </label>
              <input
                type="text"
                required
                maxLength={6}
                value={otpCode}
                onChange={(e) => setOtpCode(e.target.value)}
                placeholder="123456"
                className={`${inputBase} px-3.5 py-2.5 font-mono tracking-widest tabular-nums`}
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2.5 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white font-semibold text-sm transition-colors cursor-pointer disabled:opacity-50"
            >
              {t('authVerifyOtpBtn')}
            </button>
            <button
              type="button"
              onClick={closeAuthModal}
              className="w-full py-2 text-xs text-slate-500 hover:text-[#111827] cursor-pointer"
            >
              {t('authGuestContinue')}
            </button>
          </form>
        )}

        {/* FORGOT PASSWORD FORM */}
        {authModalTab === 'forgot' && (
          <form onSubmit={handleForgotSubmit} className="mt-5 space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                {t('authIdentifierLabel')}
              </label>
              <input
                type="text"
                required
                value={forgotIdent}
                onChange={(e) => setForgotIdent(e.target.value)}
                placeholder={t('authIdentifierPlaceholder')}
                className={`${inputBase} px-3.5 py-2.5`}
              />
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2.5 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white font-semibold text-sm transition-colors cursor-pointer disabled:opacity-50"
            >
              {t('authSendResetBtn')}
            </button>
            <button
              type="button"
              onClick={() => setAuthModalTab('login')}
              className="w-full py-1.5 text-xs text-[#0F766E] hover:text-[#0F2942] font-medium cursor-pointer"
            >
              {t('authBackToLogin')}
            </button>
          </form>
        )}

        {/* RESET PASSWORD FORM */}
        {authModalTab === 'reset' && (
          <form onSubmit={handleResetSubmit} className="mt-5 space-y-3.5">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                {t('authResetTokenLabel')}
              </label>
              <div className="relative">
                <KeyRound className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  required
                  value={resetToken}
                  onChange={(e) => setResetToken(e.target.value)}
                  className={`${inputBase} pl-9 pr-3 py-2 font-mono`}
                />
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                {t('authNewPasswordLabel')}
              </label>
              <input
                type="password"
                required
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder={t('authPasswordPlaceholder')}
                className={`${inputBase} px-3 py-2`}
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                {t('authConfirmPasswordLabel')}
              </label>
              <input
                type="password"
                required
                value={newConfirmPassword}
                onChange={(e) => setNewConfirmPassword(e.target.value)}
                placeholder={t('authConfirmPasswordPlaceholder')}
                className={`${inputBase} px-3 py-2`}
              />
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2.5 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white font-semibold text-sm transition-colors cursor-pointer disabled:opacity-50"
            >
              {t('authResetSubmitBtn')}
            </button>
            <button
              type="button"
              onClick={() => setAuthModalTab('login')}
              className="w-full py-1.5 text-xs text-[#0F766E] hover:text-[#0F2942] font-medium cursor-pointer"
            >
              {t('authBackToLogin')}
            </button>
          </form>
        )}
      </div>
    </div>
  );
};
