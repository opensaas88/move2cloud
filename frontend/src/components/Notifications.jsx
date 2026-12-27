/**
 * Notifications — Configuration des alertes de fin de migration.
 *
 * Les migrations durent souvent plusieurs heures ; un webhook Slack/Teams (ou
 * un e-mail) prévient l'opérateur dès qu'une tâche se termine (succès/échec).
 */

import { useState, useEffect } from 'react'
import { Bell, CheckCircle2, XCircle, Loader2, ChevronDown, Send } from 'lucide-react'
import { getNotificationStatus, saveNotifications, testNotification } from '../api/client'

const NOTIFY_ON = [
  { value: 'all', label: 'Succès + échecs' },
  { value: 'success', label: 'Succès uniquement' },
  { value: 'failure', label: 'Échecs uniquement' },
]

export default function Notifications() {
  const [open, setOpen] = useState(false)
  const [webhookUrl, setWebhookUrl] = useState('')
  const [notifyOn, setNotifyOn] = useState('all')
  const [emailTo, setEmailTo] = useState('')
  const [status, setStatus] = useState(null) // null | 'saving' | 'ok' | 'error'
  const [testState, setTestState] = useState(null) // null | 'testing' | 'ok' | 'error'
  const [error, setError] = useState('')
  const [serverStatus, setServerStatus] = useState(null)

  useEffect(() => {
    getNotificationStatus()
      .then((res) => {
        setServerStatus(res.data)
        setNotifyOn(res.data.notify_on || 'all')
      })
      .catch(() => { /* ignore */ })
  }, [])

  const handleSave = async () => {
    setStatus('saving'); setError('')
    try {
      const res = await saveNotifications({
        webhook_url: webhookUrl.trim(),
        notify_on: notifyOn,
        email_to: emailTo.split(',').map((e) => e.trim()).filter(Boolean),
      })
      setServerStatus(res.data)
      setStatus('ok')
    } catch (err) {
      setStatus('error')
      setError(err.response?.data?.detail || 'Enregistrement impossible')
    }
  }

  const handleTest = async () => {
    setTestState('testing'); setError('')
    try {
      await testNotification()
      setTestState('ok')
    } catch (err) {
      setTestState('error')
      setError(err.response?.data?.detail || 'Échec de l\'envoi de test')
    }
  }

  const badge =
    serverStatus?.webhook_configured || serverStatus?.email_configured ? 'ok' : null

  return (
    <section className="cfg-card cfg-notify card overflow-hidden">
      <button
        onClick={() => setOpen(!open)}
        className="cfg-head w-full flex items-center justify-between px-5 py-4 hover:bg-gray-50/60 transition-colors"
      >
        <div className="flex items-center gap-3.5">
          <div className="cfg-icon icon-badge w-10 h-10 bg-amber-50 border border-amber-100">
            <Bell className="w-5 h-5 text-amber-500" />
          </div>
          <div className="text-left">
            <h3 className="cfg-title text-[15px] font-black tracking-tight text-gray-900">Notifications de fin</h3>
            <p className="cfg-sub text-xs text-gray-400">
              Webhook Slack / Teams ou e-mail — alerte en fin de migration
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2.5">
          {badge === 'ok'
            ? <CheckCircle2 className="cfg-status tone-ok w-4 h-4 text-brand-500" />
            : <div className="cfg-status w-4 h-4 rounded-full border-2 border-gray-200" />}
          <ChevronDown className={`cfg-chevron w-4 h-4 text-gray-300 transition-transform ${open ? '' : '-rotate-90'}`} />
        </div>
      </button>

      {open && (
        <div className="cfg-body px-5 pb-5 space-y-3.5 border-t border-gray-100 pt-4">
          <div className="space-y-1.5">
            <label className="field-label">URL du webhook (Slack / Teams / générique)</label>
            <input
              value={webhookUrl}
              onChange={(e) => setWebhookUrl(e.target.value)}
              placeholder="https://hooks.slack.com/services/…"
              className="input-field font-mono text-xs"
            />
            {serverStatus?.webhook_configured && (
              <p className="cfg-hint text-xs text-gray-400">
                Webhook actif détecté : <b>{serverStatus.webhook_kind}</b>
              </p>
            )}
          </div>

          <div className="cfg-fields grid grid-cols-2 gap-3.5">
            <div className="space-y-1.5">
              <label className="field-label">Déclencher sur</label>
              <select
                value={notifyOn}
                onChange={(e) => setNotifyOn(e.target.value)}
                className="input-field"
              >
                {NOTIFY_ON.map((o) => (
                  <option key={o.value} value={o.value}>{o.label}</option>
                ))}
              </select>
            </div>
            <div className="space-y-1.5">
              <label className="field-label">E-mails (séparés par virgule)</label>
              <input
                value={emailTo}
                onChange={(e) => setEmailTo(e.target.value)}
                placeholder="ops@exemple.fr"
                className="input-field text-xs"
              />
            </div>
          </div>

          <p className="cfg-hint text-xs text-gray-400">
            L'envoi d'e-mails nécessite une configuration SMTP côté serveur (variables d'environnement).
          </p>

          {error && (
            <p className="cfg-error text-xs text-red-500 bg-red-50 border border-red-100 px-3 py-2 rounded-lg">{error}</p>
          )}

          <div className="cfg-actions flex gap-2.5">
            <button
              onClick={handleSave}
              disabled={status === 'saving'}
              className="cfg-btn cfg-btn-main flex-1 py-2.5 rounded-xl text-sm font-semibold transition-all
                bg-amber-50 text-amber-600 hover:bg-amber-100 disabled:opacity-40"
            >
              {status === 'saving' ? 'Enregistrement…' : status === 'ok' ? 'Enregistré ✓' : 'Enregistrer'}
            </button>
            <button
              onClick={handleTest}
              disabled={testState === 'testing'}
              className="cfg-btn inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-sm font-semibold border border-gray-200 text-gray-600 hover:bg-gray-50 disabled:opacity-40"
            >
              {testState === 'testing'
                ? <Loader2 className="w-4 h-4 animate-spin" />
                : testState === 'ok'
                  ? <CheckCircle2 className="tone-ok w-4 h-4 text-brand-500" />
                  : testState === 'error'
                    ? <XCircle className="w-4 h-4 text-red-500" />
                    : <Send className="w-4 h-4" />}
              Tester
            </button>
          </div>
        </div>
      )}
    </section>
  )
}
