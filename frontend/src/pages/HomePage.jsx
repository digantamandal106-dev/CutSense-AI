import { useEffect, useRef, useState } from 'react'
import {
  checkHealth,
  getProject,
  listProjects,
  uploadVideo,
} from '../services/api'

const STATUS_LABELS = {
  checking: 'Checking…',
  connected: 'Backend Connected',
  disconnected: 'Backend Offline',
}

const ACCEPTED_VIDEO_EXTENSIONS = '.mp4,.mov,.mkv,.avi,.webm,.m4v'

function formatDuration(seconds) {
  if (typeof seconds !== 'number' || Number.isNaN(seconds) || seconds < 0) {
    return '—'
  }
  const mins = Math.floor(seconds / 60)
  const secs = (seconds % 60).toFixed(1).padStart(4, '0')
  return mins > 0 ? `${mins}:${secs} (${seconds.toFixed(2)}s)` : `${seconds.toFixed(2)}s`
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

function HomePage() {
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

  const fileInputRef = useRef(null)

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

    try {
      const created = await uploadVideo(selectedFile)
      setActiveProject(created)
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
    setLoadingProjectId(project.id)
    setUploadError('')
    setUploadSuccess('')
    try {
      const details = await getProject(project.id)
      setActiveProject(details)
    } catch (err) {
      setActiveProject(project)
      setUploadError(
        err instanceof Error ? err.message : 'Could not refresh project details.',
      )
    } finally {
      setLoadingProjectId('')
    }
  }

  const metadata = activeProject?.metadata ?? null
  const resolutionText =
    metadata?.width && metadata?.height
      ? `${metadata.width} × ${metadata.height}`
      : '—'
  const fpsText =
    metadata?.fps != null
      ? `${metadata.fps} fps`
      : '—'

  return (
    <main className="cs-home">
      <header className="cs-topbar">
        <div>
          <h1 className="cs-title">CutSense AI</h1>
          <p className="cs-subtitle">
            Local Windows workspace · Phase 2 Audio Extraction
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
        <section className="cs-panel" aria-label="Upload video and extract audio">
          <h2 className="cs-panel-title">1. Import Local Video</h2>
          <p className="cs-panel-desc">
            Choose a video on your PC to extract a clean 16 kHz mono WAV file for
            future AI analysis. Your original file is never modified or uploaded to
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
                <span
                  className={`cs-pill ${
                    activeProject.audio_ready ? 'cs-pill-ok' : 'cs-pill-warn'
                  }`}
                >
                  {activeProject.audio_ready ? 'WAV Ready' : 'WAV Missing'}
                </span>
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
            </div>
          )}
        </section>

        <aside className="cs-panel" aria-label="Recent projects">
          <h2 className="cs-panel-title">Recent Projects</h2>
          <p className="cs-panel-desc">
            Select a project to inspect its extracted video and audio metadata.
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
                return (
                  <li key={project.id}>
                    <button
                      type="button"
                      className={`cs-project-item ${
                        isActive ? 'cs-project-item-active' : ''
                      }`}
                      onClick={() => handleSelectProject(project)}
                      disabled={isLoading}
                    >
                      <div className="cs-project-top">
                        <span className="cs-project-name">
                          {project.source_filename}
                        </span>
                        <span
                          className={`cs-pill ${
                            project.audio_ready ? 'cs-pill-ok' : 'cs-pill-warn'
                          }`}
                        >
                          {isLoading
                            ? 'Loading…'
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
