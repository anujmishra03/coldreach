import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { api, getToken, setToken } from '../api/client'
import { AuthProvider } from '../context/AuthContext'
import { AuthPage } from '../pages/AuthPage'
import { EmailsPage } from '../pages/EmailsPage'
import { LandingPage } from '../pages/LandingPage'
import { Stepper } from '../components/ui'

function jsonResponse(data: unknown, status = 200) {
  return {
    ok: status < 400,
    status,
    json: async () => data,
  } as Response
}

describe('frontend', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
  })

  afterEach(() => {
    cleanup()
  })

  it('renders the landing page and full workflow', () => {
    render(<MemoryRouter><LandingPage /></MemoryRouter>)
    expect(screen.getByText(/Personalized cold email outreach/i)).toBeInTheDocument()
    expect(screen.getByText('Upload Resume')).toBeInTheDocument()
    expect(screen.getByText('Track Results')).toBeInTheDocument()
  })

  it('highlights the active workflow step', () => {
    render(<Stepper active={3} />)
    expect(screen.getByText('AI Personalization').className).toContain('font-medium')
    expect(screen.getByText('Track Results').className).toContain('text-slate-500')
  })

  it('attaches bearer token and parses API errors', async () => {
    setToken('test-token')
    const fetchMock = vi.fn().mockResolvedValueOnce(jsonResponse({ status: 'ok' }))
    vi.stubGlobal('fetch', fetchMock)
    await api.get('/api/profile')
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/profile',
      expect.objectContaining({ headers: expect.any(Headers) }),
    )
    const headers = fetchMock.mock.calls[0][1].headers as Headers
    expect(headers.get('Authorization')).toBe('Bearer test-token')

    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(jsonResponse({ detail: 'Invalid input' }, 400)))
    await expect(api.post('/api/drafts', {})).rejects.toThrow('Invalid input')
    expect(getToken()).toBe('test-token')
    vi.unstubAllGlobals()
  })

  it('registers a user and stores the session token', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ access_token: 'abc', user: { id: '1', email: 'jane@example.com', full_name: 'Jane', created_at: '2026-01-01' } }, 201),
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<AuthProvider><MemoryRouter><AuthPage mode="register" /></MemoryRouter></AuthProvider>)
    fireEvent.change(screen.getByPlaceholderText('Jane Doe'), { target: { value: 'Jane Doe' } })
    fireEvent.change(screen.getByPlaceholderText('you@example.com'), { target: { value: 'jane@example.com' } })
    fireEvent.change(screen.getByLabelText(/Password/i), { target: { value: 'strongpassword123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))
    await waitFor(() => expect(getToken()).toBe('abc'))
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/auth/register',
      expect.objectContaining({ method: 'POST' }),
    )
    vi.unstubAllGlobals()
  })

  it('loads generated emails and approves a selected email', async () => {
    const email = {
      id: 'e1', campaign_id: 'c1', contact_id: 'p1',
      recipient_name: 'Alex', company: 'Example Co', recipient_email: 'alex@example.com',
      subject: 'Hello Alex', body: 'A personalized message', resume_attached: false,
      personalization_status: 'template_fallback', personalization_mode: 'template',
      personalization_notes: '', conservative: true, approval_status: 'pending',
      send_status: 'pending', error_message: '', sent_at: null, accepted_at: null, replied_at: null,
    }
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.includes('/api/campaigns')) return Promise.resolve(jsonResponse([]))
      if (init?.method === 'PATCH') return Promise.resolve(jsonResponse({ ...email, approval_status: 'approved' }))
      return Promise.resolve(jsonResponse([email]))
    })
    vi.stubGlobal('fetch', fetchMock)
    render(<EmailsPage />)
    await waitFor(() => expect(screen.getByDisplayValue('Hello Alex')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: /Approve$/i }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(
      '/api/emails/e1',
      expect.objectContaining({ method: 'PATCH' }),
    ))
    vi.unstubAllGlobals()
  })
})
