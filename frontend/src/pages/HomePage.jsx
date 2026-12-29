import { useEffect, useRef, useState } from 'react'
import {
  checkHealth,
  deleteProject,
  getAnalysisResults,
  getProject,
  getVadResults,
  listProjects,
  runAnalysis,
  runVad,
  uploadVideo,
} from '../services/api'

const STATUS_LABELS = {
  checking: 'Checking…',
  connected: 'Backend Connected',
  disconnected: 'Backend Offline',
}

const ACCEPTED_VIDEO_EXTENSIONS = '.mp4,.mov,.mkv,.avi,.webm,.m4v'

const MODEL_OPTIONS = [
  { value: 'tiny', label: 'tiny (Fastest)' },
  { value: 'base', label: 'base (Light)' },
  { value: 'small', label: 'small (Recommended)' },
  { value: 'medium', label: 'medium (High Accuracy)' },
]

const LANGUAGE_OPTIONS = [
  { value: 'auto', label: 'Auto' },
  { value: 'bn', label: 'Bengali' },
  { value: 'en', label: 'English' },
]

const DEVICE_OPTIONS = [
  { value: 'auto', label: 'Auto (GPU → CPU fallback)' },
  { value: 'cpu', label: 'CPU Only' },
]

function formatDuration(seconds) {
  if (typeof seconds !== 'number' || Number.isNaN(seconds) || seconds < 0) {
    return '—'
  }
  const mins = Math.floor(seconds / 60)
  const secs = (seconds % 60).toFixed(1).padStart(4, '0')
  return mins > 0 ? `${mins}:${secs} (${seconds.toFixed(2)}s)` : `${seconds.toFixed(2)}s`
}

function formatTimeShort(seconds) {
  if (typeof seconds !== 'number' || Number.isNaN(seconds) || seconds < 0) {
    return '—'
  }
  const mins = Math.floor(seconds / 60)
  const secs = (seconds % 60).toFixed(2).padStart(5, '0')
  return `${mins}:${secs}`
}

function formatFileSize(bytes) {
  if (typeof bytes !== 'number' || bytes < 0) {
    return ''
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`
  }
  if (bytes < 1024 * 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  }
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`
}

function formatTimestamp(isoString) {
  if (!isoString) {
    return ''
  }
  const parsed = new Date(isoString)
  if (Number.isNaN(parsed.getTime())) {
    return isoString
  }
  return parsed.toLocaleString()
}

function getDecisionClass(decision) {
  if (decision === 'KEEP') {
    return 'cs-decision cs-decision-keep'
  }
  if (decision === 'DELETE') {
    return 'cs-decision cs-decision-delete'
  }
  return 'cs-decision cs-decision-review'
}

function HomePage({ onOpenEditor }) {
  const [backendStatus, setBackendStatus] = useState('checking')
  const [health, setHealth] = useState(null)

  const [selectedFile, setSelectedFile] = useState(null)
  const [extracting, setExtracting] = useState(false)
  const [uploadError, setUploadError] = useState('')
  const [uploadSuccess, setUploadSuccess] = useState('')

  const [projects, setProjects] = useState([])
  const [projectsError, setProjectsError] = useState('')
  const [activeProject, setActiveProject] = useState(null)
  const [loadingProjectId, setLoadingProjectId] = useState('')
  const [confirmDeleteId, setConfirmDeleteId] = useState('')
  const [deletingProjectId, setDeletingProjectId] = useState('')

  const [vadResult, setVadResult] = useState(null)
  const [vadRunning, setVadRunning] = useState(false)
  const [analysisResult, setAnalysisResult] = useState(null)
  const [analysisRunning, setAnalysisRunning] = useState(false)
  const [loadingSavedResults, setLoadingSavedResults] = useState(false)
  const [analysisError, setAnalysisError] = useState('')

  const [modelSize, setModelSize] = useState('small')
  const [language, setLanguage] = useState('auto')
  const [devicePreference, setDevicePreference] = useState('auto')

  const fileInputRef = useRef(null)
  const activeProjectIdRef = useRef('')

  useEffect(() => {
    const controller = new AbortController()

    checkHealth(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setHealth(data)
          setBackendStatus('connected')
        }
      })
      .catch((err) => {
        if (err?.name === 'AbortError' || controller.signal.aborted) {
          return
        }
        setHealth(null)
        setBackendStatus('disconnected')
      })

    listProjects(controller.signal)
      .then((items) => {
        if (!controller.signal.aborted) {
          setProjects(Array.isArray(items) ? items : [])
          setProjectsError('')
        }
      })
      .catch((err) => {
        if (err?.name === 'AbortError' || controller.signal.aborted) {
          return
        }
        setProjectsError(
          err instanceof Error ? err.message : 'Unable to load recent projects.',
        )
      })

    return () => {
      controller.abort()
    }
  }, [])

  const handleRetryConnection = async () => {
    setBackendStatus('checking')
    setProjectsError('')
    try {
      const data = await checkHealth()
      setHealth(data)
      setBackendStatus('connected')
      try {
        const items = await listProjects()
        setProjects(Array.isArray(items) ? items : [])
      } catch (err) {
        setProjectsError(
          err instanceof Error ? err.message : 'Unable to load recent projects.',
        )
      }
    } catch {
      setHealth(null)
      setBackendStatus('disconnected')
    }
  }

  const handleFileChange = (event) => {
    const file = event.target.files?.[0] ?? null
    setSelectedFile(file)
    setUploadError('')
    setUploadSuccess('')
  }

  const handleExtractAudio = async () => {
    if (!selectedFile || extracting || backendStatus !== 'connected') {
      return
    }

    setExtracting(true)
    setUploadError('')
    setUploadSuccess('')
    setAnalysisError('')

    try {
      const created = await uploadVideo(selectedFile)
      activeProjectIdRef.current = created.id
      setConfirmDeleteId('')
      setActiveProject(created)
      setVadResult(null)
      setAnalysisResult(null)
      setUploadSuccess(
        `Audio extracted for "${created.source_filename}" (16 kHz, mono, 16-bit PCM WAV).`,
      )
      setSelectedFile(null)
      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
      const items = await listProjects()
      setProjects(Array.isArray(items) ? items : [])
      setProjectsError('')
    } catch (err) {
      setUploadError(
        err instanceof Error ? err.message : 'Failed to extract audio from video.',
      )
    } finally {
      setExtracting(false)
    }
  }

  const handleSelectProject = async (project) => {
    activeProjectIdRef.current = project.id
    setConfirmDeleteId('')
    setLoadingProjectId(project.id)
    setUploadError('')
    setUploadSuccess('')
    setAnalysisError('')
    setVadResult(null)
    setAnalysisResult(null)

    let selectedDetails = project
    try {
      selectedDetails = await getProject(project.id)
      if (activeProjectIdRef.current === project.id) {
        setActiveProject(selectedDetails)
      }
    } catch (err) {
      if (activeProjectIdRef.current === project.id) {
        setActiveProject(project)
        setUploadError(
          err instanceof Error ? err.message : 'Could not refresh project details.',
        )
      }
    } finally {
      if (activeProjectIdRef.current === project.id) {
        setLoadingProjectId('')
      }
    }

    if (activeProjectIdRef.current !== project.id) {
      return
    }

    if (selectedDetails?.status === 'analyzed') {
      setLoadingSavedResults(true)
      try {
        const saved = await getAnalysisResults(selectedDetails.id)
        if (activeProjectIdRef.current === selectedDetails.id) {
          setAnalysisResult(saved)
        }
      } catch (err) {
        if (activeProjectIdRef.current === selectedDetails.id) {
          setAnalysisError(
            err instanceof Error
              ? err.message
              : 'Could not load saved analysis results.',
          )
        }
      } finally {
        if (activeProjectIdRef.current === selectedDetails.id) {
          setLoadingSavedResults(false)
        }
      }
    } else if (selectedDetails?.status === 'vad_completed') {
      setLoadingSavedResults(true)
      try {
        const saved = await getVadResults(selectedDetails.id)
        if (activeProjectIdRef.current === selectedDetails.id) {
          setVadResult(saved)
        }
      } catch (err) {
        if (activeProjectIdRef.current === selectedDetails.id) {
          setAnalysisError(
            err instanceof Error
              ? err.message
              : 'Could not load saved voice detection results.',
          )
        }
      } finally {
        if (activeProjectIdRef.current === selectedDetails.id) {
          setLoadingSavedResults(false)
        }
      }
    }
  }

  const handleRequestDelete = (projectId, event) => {
    event?.stopPropagation()
    if (deletingProjectId) {
      return
    }
    setConfirmDeleteId(projectId)
    setUploadError('')
  }

  const handleCancelDelete = (event) => {
    event?.stopPropagation()
    setConfirmDeleteId('')
  }

  const handleConfirmDelete = async (project, event) => {
    event?.stopPropagation()
    if (deletingProjectId || backendStatus !== 'connected') {
      return
    }

    setDeletingProjectId(project.id)
    setUploadError('')
    setUploadSuccess('')
    setAnalysisError('')

    try {
      await deleteProject(project.id)
      setProjects((prev) => prev.filter((item) => item.id !== project.id))
      if (activeProjectIdRef.current === project.id) {
        activeProjectIdRef.current = ''
        setActiveProject(null)
        setVadResult(null)
        setAnalysisResult(null)
        setLoadingSavedResults(false)
      }
      setConfirmDeleteId('')
      setUploadSuccess(
        `Deleted project "${project.source_filename}" and its local media/export folders.`,
      )
    } catch (err) {
      setUploadError(
        err instanceof Error ? err.message : 'Failed to delete saved project.',
      )
    } finally {
      setDeletingProjectId('')
    }
  }

  const handleRunVad = async () => {
    if (
      !activeProject ||
      !activeProject.audio_ready ||
      vadRunning ||
      analysisRunning ||
      backendStatus !== 'connected'
    ) {
      return
    }

    const targetId = activeProject.id
    setVadRunning(true)
    setAnalysisError('')

    try {
      const result = await runVad(targetId)
      if (activeProjectIdRef.current === targetId) {
        setVadResult(result)
        setAnalysisResult(null)
        setActiveProject((prev) =>
          prev && prev.id === targetId ? { ...prev, status: result.status } : prev,
        )
      }
      const items = await listProjects()
      setProjects(Array.isArray(items) ? items : [])
    } catch (err) {
      if (activeProjectIdRef.current === targetId) {
        setAnalysisError(
          err instanceof Error ? err.message : 'Voice detection failed.',
        )
      }
    } finally {
      if (activeProjectIdRef.current === targetId) {
        setVadRunning(false)
      }
    }
  }

  const handleRunAnalysis = async () => {
    if (
      !activeProject ||
      !activeProject.audio_ready ||
      analysisRunning ||
      vadRunning ||
      backendStatus !== 'connected'
    ) {
      return
    }

    const targetId = activeProject.id
    setAnalysisRunning(true)
    setAnalysisError('')

    try {
      const result = await runAnalysis(targetId, {
        model_size: modelSize,
        language,
        device_preference: devicePreference,
      })
      if (activeProjectIdRef.current === targetId) {
        setAnalysisResult(result)
        setVadResult(null)
        setActiveProject((prev) =>
          prev && prev.id === targetId ? { ...prev, status: result.status } : prev,
        )
      }
      const items = await listProjects()
      setProjects(Array.isArray(items) ? items : [])
    } catch (err) {
      if (activeProjectIdRef.current === targetId) {
        setAnalysisError(
          err instanceof Error ? err.message : 'Full analysis failed.',
        )
      }
    } finally {
      if (activeProjectIdRef.current === targetId) {
        setAnalysisRunning(false)
      }
    }
  }

  const metadata = activeProject?.metadata ?? null
  const resolutionText =
    metadata?.width && metadata?.height
      ? `${metadata.width} × ${metadata.height}`
      : '—'
  const fpsText = metadata?.fps != null ? `${metadata.fps} fps` : '—'

  const activeResults = analysisResult ?? vadResult
  const showTranscriptColumn = Boolean(analysisResult)
  const canOpenEditor = Boolean(
    activeProject &&
      activeProject.audio_ready &&
      (activeProject.status === 'analyzed' ||
        activeProject.status === 'vad_completed' ||
        activeResults),
  )

  return (
    <main className="cs-home">
      <header className="cs-topbar">
        <div>
          <h1 className="cs-title">CutSense AI</h1>
          <p className="cs-subtitle">
            Local Windows workspace · Phase 4 Transcription &amp; Decision Engine
          </p>
        </div>

        <div className="cs-topbar-status">
          <span className={`cs-badge cs-badge-${backendStatus}`}>
            <span className="cs-dot" aria-hidden="true" />
            {STATUS_LABELS[backendStatus]}
          </span>
          {backendStatus === 'connected' && health && (
            <span className="cs-meta-chip">
              Python {health.python_version} · FFmpeg{' '}
              {health.ffmpeg_available ? 'Ready' : 'Missing'}
            </span>
          )}
          {backendStatus === 'disconnected' && (
            <button
              type="button"
              className="cs-button cs-button-sm"
              onClick={handleRetryConnection}
            >
              Retry
            </button>
          )}
        </div>
      </header>

      <div className="cs-layout">
        <section className="cs-panel" aria-label="Upload video and run analysis">
          <h2 className="cs-panel-title">1. Import Local Video</h2>
          <p className="cs-panel-desc">
            Choose a video on your PC to extract a clean 16 kHz mono WAV file for
            local AI analysis. Your original file is never modified or uploaded to
            the cloud.
          </p>

          <div className="cs-upload-box">
            <input
              ref={fileInputRef}
              id="video-file-input"
              type="file"
              accept={ACCEPTED_VIDEO_EXTENSIONS}
              className="cs-file-input"
              onChange={handleFileChange}
              disabled={extracting}
            />
            <label htmlFor="video-file-input" className="cs-file-label">
              {selectedFile ? (
                <>
                  <span className="cs-file-name">{selectedFile.name}</span>
                  <span className="cs-file-size">
                    {formatFileSize(selectedFile.size)}
                  </span>
                </>
              ) : (
                <>
                  <span className="cs-file-name">Select a video file</span>
                  <span className="cs-file-size">
                    Supported: MP4, MOV, MKV, AVI, WebM, M4V (max 4 GB)
                  </span>
                </>
              )}
            </label>

            <button
              type="button"
              className="cs-button cs-button-primary"
              onClick={handleExtractAudio}
              disabled={!selectedFile || extracting || backendStatus !== 'connected'}
            >
              {extracting ? 'Extracting Audio…' : 'Extract Audio'}
            </button>
          </div>

          {extracting && (
            <p className="cs-loading-note" role="status">
              Copying video locally, inspecting metadata with FFprobe, and extracting
              WAV audio with FFmpeg…
            </p>
          )}

          {uploadError && (
            <div className="cs-banner cs-banner-error" role="alert">
              {uploadError}
            </div>
          )}

          {uploadSuccess && (
            <div className="cs-banner cs-banner-success" role="status">
              {uploadSuccess}
            </div>
          )}

          {activeProject && metadata && (
            <div className="cs-result">
              <div className="cs-result-header">
                <h3 className="cs-result-title">Project Details</h3>
                <div className="cs-header-actions">
                  <span
                    className={`cs-pill ${
                      activeProject.audio_ready ? 'cs-pill-ok' : 'cs-pill-warn'
                    }`}
                  >
                    {activeProject.audio_ready ? 'WAV Ready' : 'WAV Missing'}
                  </span>
                  {confirmDeleteId === activeProject.id ? (
                    <div className="cs-delete-confirm-inline">
                      <button
                        type="button"
                        className="cs-button cs-button-sm cs-button-danger"
                        onClick={(e) => handleConfirmDelete(activeProject, e)}
                        disabled={
                          Boolean(deletingProjectId) ||
                          vadRunning ||
                          analysisRunning ||
                          backendStatus !== 'connected'
                        }
                      >
                        {deletingProjectId === activeProject.id
                          ? 'Deleting…'
                          : 'Confirm Delete'}
                      </button>
                      <button
                        type="button"
                        className="cs-button cs-button-sm"
                        onClick={handleCancelDelete}
                        disabled={deletingProjectId === activeProject.id}
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="cs-button cs-button-sm cs-button-danger-ghost"
                      onClick={(e) => handleRequestDelete(activeProject.id, e)}
                      disabled={
                        Boolean(deletingProjectId) ||
                        vadRunning ||
                        analysisRunning ||
                        backendStatus !== 'connected'
                      }
                    >
                      Delete Project
                    </button>
                  )}
                </div>
              </div>

              {metadata.is_vfr && (
                <div className="cs-banner cs-banner-warn" role="alert">
                  <strong>Variable Frame Rate (VFR) detected.</strong>{' '}
                  Reported rate: {metadata.r_frame_rate ?? '—'}, average rate:{' '}
                  {metadata.avg_frame_rate ?? '—'}. Audio timestamps stay accurate,
                  though later video cutting may need VFR handling.
                </div>
              )}

              <div className="cs-grid">
                <div className="cs-row">
                  <span className="cs-label">Filename</span>
                  <span className="cs-value">{activeProject.source_filename}</span>
                </div>
                <div className="cs-row">
                  <span className="cs-label">Duration</span>
                  <span className="cs-value">
                    {formatDuration(metadata.duration_seconds)}
                  </span>
                </div>
                <div className="cs-row">
                  <span className="cs-label">Resolution</span>
                  <span className="cs-value">{resolutionText}</span>
                </div>
                <div className="cs-row">
                  <span className="cs-label">Frame Rate (FPS)</span>
                  <span className="cs-value">
                    {fpsText}
                    {metadata.is_vfr ? ' (VFR)' : ''}
                  </span>
                </div>
                <div className="cs-row">
                  <span className="cs-label">WAV Audio</span>
                  <span
                    className={`cs-value ${
                      activeProject.audio_ready ? 'cs-value-ok' : 'cs-value-warn'
                    }`}
                  >
                    {activeProject.audio_ready
                      ? `Ready · ${metadata.wav_sample_rate ?? 16000} Hz · ${
                          metadata.wav_channels ?? 1
                        } ch PCM`
                      : 'Not available'}
                  </span>
                </div>
                <div className="cs-row">
                  <span className="cs-label">Codecs</span>
                  <span className="cs-value">
                    {metadata.video_codec ?? 'none'} / {metadata.audio_codec ?? 'none'}
                  </span>
                </div>
              </div>

              <div className="cs-vad-section">
                <div className="cs-result-header">
                  <div>
                    <h3 className="cs-result-title">
                      2. Voice Detection &amp; Transcription
                    </h3>
                    <p className="cs-vad-sub">
                      Silero VAD runs on CPU (0 MB VRAM). Faster-Whisper uses RTX
                      2050 CUDA 12 with automatic CPU int8 fallback.
                    </p>
                  </div>
                </div>

                <div className="cs-controls-grid">
                  <label className="cs-field">
                    <span className="cs-field-label">Whisper Model</span>
                    <select
                      className="cs-select"
                      value={modelSize}
                      onChange={(e) => setModelSize(e.target.value)}
                      disabled={analysisRunning || vadRunning}
                    >
                      {MODEL_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label className="cs-field">
                    <span className="cs-field-label">Language</span>
                    <select
                      className="cs-select"
                      value={language}
                      onChange={(e) => setLanguage(e.target.value)}
                      disabled={analysisRunning || vadRunning}
                    >
                      {LANGUAGE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label className="cs-field">
                    <span className="cs-field-label">Device</span>
                    <select
                      className="cs-select"
                      value={devicePreference}
                      onChange={(e) => setDevicePreference(e.target.value)}
                      disabled={analysisRunning || vadRunning}
                    >
                      {DEVICE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                <div className="cs-action-row">
                  <button
                    type="button"
                    className="cs-button cs-button-primary"
                    onClick={handleRunAnalysis}
                    disabled={
                      !activeProject.audio_ready ||
                      analysisRunning ||
                      vadRunning ||
                      backendStatus !== 'connected'
                    }
                  >
                    {analysisRunning
                      ? 'Running Full Analysis…'
                      : 'Run Full Analysis (VAD + Transcription)'}
                  </button>

                  <button
                    type="button"
                    className="cs-button"
                    onClick={handleRunVad}
                    disabled={
                      !activeProject.audio_ready ||
                      vadRunning ||
                      analysisRunning ||
                      backendStatus !== 'connected'
                    }
                  >
                    {vadRunning ? 'Running VAD…' : 'VAD Only'}
                  </button>

                  {canOpenEditor && onOpenEditor && (
                    <button
                      type="button"
                      className="cs-button cs-button-accent"
                      onClick={() => onOpenEditor(activeProject)}
                    >
                      Open Timeline Editor
                    </button>
                  )}
                </div>

                {(analysisRunning || vadRunning || loadingSavedResults) && (
                  <p className="cs-loading-note" role="status">
                    {analysisRunning
                      ? `Running Silero VAD + Faster-Whisper (${modelSize}). First use of a model downloads it locally into models/faster-whisper/.`
                      : vadRunning
                        ? 'Analyzing WAV audio offline with Silero VAD ONNX on CPU…'
                        : 'Loading saved results…'}
                  </p>
                )}

                {analysisError && (
                  <div className="cs-banner cs-banner-error" role="alert">
                    {analysisError}
                  </div>
                )}

                {analysisResult && (
                  <div className="cs-runtime-badges">
                    <span
                      className={`cs-pill ${
                        analysisResult.fallback_used
                          ? 'cs-pill-amber'
                          : analysisResult.device_used === 'cuda'
                            ? 'cs-pill-ok'
                            : 'cs-pill-info'
                      }`}
                    >
                      {analysisResult.device_used.toUpperCase()} ·{' '}
                      {analysisResult.compute_type_used}
                      {analysisResult.fallback_used ? ' (CPU Fallback)' : ''}
                    </span>
                    <span className="cs-pill cs-pill-muted">
                      Model: {analysisResult.model_size}
                    </span>
                    <span className="cs-pill cs-pill-muted">
                      Lang:{' '}
                      {analysisResult.detected_language ??
                        analysisResult.language_requested}
                      {analysisResult.language_probability != null
                        ? ` (${Math.round(
                            analysisResult.language_probability * 100,
                          )}%)`
                        : ''}
                    </span>
                  </div>
                )}

                {analysisResult?.fallback_used && analysisResult.fallback_reason && (
                  <div className="cs-banner cs-banner-warn" role="status">
                    <strong>Automatic CPU fallback used.</strong>{' '}
                    {analysisResult.fallback_reason}
                  </div>
                )}

                {activeResults && (
                  <div className="cs-vad-results">
                    <div className="cs-summary-grid">
                      <div className="cs-stat-card">
                        <span className="cs-stat-label">Total</span>
                        <span className="cs-stat-value">
                          {activeResults.summary.total_duration.toFixed(2)}s
                        </span>
                        <span className="cs-stat-sub">
                          {activeResults.summary.segment_count} segments
                        </span>
                      </div>
                      <div className="cs-stat-card cs-stat-keep">
                        <span className="cs-stat-label">Speech (KEEP)</span>
                        <span className="cs-stat-value">
                          {activeResults.summary.speech_duration.toFixed(2)}s
                        </span>
                        <span className="cs-stat-sub">
                          {activeResults.summary.keep_count} segments
                        </span>
                      </div>
                      <div className="cs-stat-card cs-stat-delete">
                        <span className="cs-stat-label">Silence (DELETE)</span>
                        <span className="cs-stat-value">
                          {activeResults.summary.silence_duration.toFixed(2)}s
                        </span>
                        <span className="cs-stat-sub">
                          {activeResults.summary.delete_count} segments
                        </span>
                      </div>
                      <div className="cs-stat-card cs-stat-review">
                        <span className="cs-stat-label">Review</span>
                        <span className="cs-stat-value">
                          {activeResults.summary.review_duration.toFixed(2)}s
                        </span>
                        <span className="cs-stat-sub">
                          {activeResults.summary.review_count} segments
                        </span>
                      </div>
                    </div>

                    <div className="cs-segment-table-wrap">
                      <table className="cs-segment-table">
                        <thead>
                          <tr>
                            <th>#</th>
                            <th>Start</th>
                            <th>End</th>
                            <th>Duration</th>
                            <th>Type</th>
                            <th>Decision</th>
                            {showTranscriptColumn && <th>Transcript</th>}
                            <th>Reason</th>
                          </tr>
                        </thead>
                        <tbody>
                          {activeResults.segments.map((seg) => (
                            <tr key={seg.id}>
                              <td className="cs-mono">{seg.id}</td>
                              <td className="cs-mono">{formatTimeShort(seg.start)}</td>
                              <td className="cs-mono">{formatTimeShort(seg.end)}</td>
                              <td className="cs-mono">{seg.duration.toFixed(2)}s</td>
                              <td className="cs-seg-type">{seg.segment_type}</td>
                              <td>
                                <span className={getDecisionClass(seg.decision)}>
                                  {seg.decision}
                                </span>
                              </td>
                              {showTranscriptColumn && (
                                <td className="cs-seg-transcript">
                                  {seg.transcript ? (
                                    seg.transcript
                                  ) : (
                                    <span className="cs-muted-dash">—</span>
                                  )}
                                </td>
                              )}
                              <td className="cs-seg-reason">{seg.reason}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </section>

        <aside className="cs-panel" aria-label="Recent projects">
          <h2 className="cs-panel-title">Recent Projects</h2>
          <p className="cs-panel-desc">
            Select a project to inspect metadata, VAD, and transcription results.
          </p>

          {projectsError && (
            <div className="cs-banner cs-banner-error" role="alert">
              {projectsError}
            </div>
          )}

          {!projectsError && projects.length === 0 && (
            <div className="cs-empty-state">
              No projects yet. Import a video and click{' '}
              <strong>Extract Audio</strong> to create your first local project.
            </div>
          )}

          {projects.length > 0 && (
            <ul className="cs-project-list">
              {projects.map((project) => {
                const isActive = activeProject?.id === project.id
                const isLoading = loadingProjectId === project.id
                const isDeleting = deletingProjectId === project.id
                const isConfirming = confirmDeleteId === project.id
                const isBusy = isActive && (vadRunning || analysisRunning)
                const isAnalyzed = project.status === 'analyzed'
                const isVadDone = project.status === 'vad_completed'
                return (
                  <li key={project.id}>
                    <div
                      className={`cs-project-card ${
                        isActive ? 'cs-project-card-active' : ''
                      }`}
                    >
                      <button
                        type="button"
                        className="cs-project-item-main"
                        onClick={() => handleSelectProject(project)}
                        disabled={isLoading || isDeleting}
                      >
                        <div className="cs-project-top">
                          <span className="cs-project-name">
                            {project.source_filename}
                          </span>
                          <span
                            className={`cs-pill ${
                              isAnalyzed
                                ? 'cs-pill-accent'
                                : isVadDone
                                  ? 'cs-pill-info'
                                  : project.audio_ready
                                    ? 'cs-pill-ok'
                                    : 'cs-pill-warn'
                            }`}
                          >
                            {isLoading
                              ? 'Loading…'
                              : isAnalyzed
                                ? 'Analyzed'
                                : isVadDone
                                  ? 'VAD Done'
                                  : project.audio_ready
                                    ? 'Ready'
                                    : 'No WAV'}
                          </span>
                        </div>
                        <div className="cs-project-meta">
                          <span>
                            {formatDuration(project.metadata?.duration_seconds)}
                          </span>
                          <span>·</span>
                          <span>
                            {project.metadata?.width && project.metadata?.height
                              ? `${project.metadata.width}×${project.metadata.height}`
                              : 'Audio'}
                          </span>
                          {project.metadata?.is_vfr && (
                            <>
                              <span>·</span>
                              <span className="cs-vfr-tag">VFR</span>
                            </>
                          )}
                        </div>
                        <div className="cs-project-date">
                          {formatTimestamp(project.created_at)}
                        </div>
                      </button>

                      <div className="cs-project-actions">
                        {isConfirming ? (
                          <div className="cs-delete-confirm-inline">
                            <span className="cs-delete-confirm-label">
                              Delete local files?
                            </span>
                            <button
                              type="button"
                              className="cs-button cs-button-sm cs-button-danger"
                              onClick={(e) => handleConfirmDelete(project, e)}
                              disabled={
                                Boolean(deletingProjectId) ||
                                isBusy ||
                                backendStatus !== 'connected'
                              }
                            >
                              {isDeleting ? 'Deleting…' : 'Confirm Delete'}
                            </button>
                            <button
                              type="button"
                              className="cs-button cs-button-sm"
                              onClick={handleCancelDelete}
                              disabled={isDeleting}
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            className="cs-button cs-button-sm cs-button-danger-ghost"
                            onClick={(e) => handleRequestDelete(project.id, e)}
                            disabled={
                              Boolean(deletingProjectId) ||
                              isBusy ||
                              backendStatus !== 'connected'
                            }
                          >
                            Delete
                          </button>
                        )}
                      </div>
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </aside>
      </div>
    </main>
  )
}

export default HomePage
