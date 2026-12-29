import { useEffect, useState } from 'react'
import {
  exportProjectJson,
  exportProjectMp4,
  exportProjectWav,
  exportProjectXml,
  getExportDownloadUrl,
  getTimeline,
} from '../services/api'

function formatBytes(bytes) {
  if (typeof bytes !== 'number' || Number.isNaN(bytes) || bytes < 0) {
    return '—'
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`
  }
  if (bytes < 1024 * 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
  }
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`
}

function ExportPage({ project, onBackToEditor, onBackToHome }) {
  const [timeline, setTimeline] = useState(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')

  const [xmlExporting, setXmlExporting] = useState(false)
  const [xmlResult, setXmlResult] = useState(null)
  const [xmlError, setXmlError] = useState('')

  const [jsonExporting, setJsonExporting] = useState(false)
  const [jsonResult, setJsonResult] = useState(null)
  const [jsonError, setJsonError] = useState('')

  const [mp4Exporting, setMp4Exporting] = useState(false)
  const [mp4Result, setMp4Result] = useState(null)
  const [mp4Error, setMp4Error] = useState('')

  const [wavExporting, setWavExporting] = useState(false)
  const [wavResult, setWavResult] = useState(null)
  const [wavError, setWavError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    getTimeline(project.id, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setTimeline(data)
          setLoadError('')
          setLoading(false)
        }
      })
      .catch((err) => {
        if (err?.name === 'AbortError' || controller.signal.aborted) {
          return
        }
        setLoadError(
          err instanceof Error
            ? err.message
            : 'Could not load timeline summary for export.',
        )
        setLoading(false)
      })

    return () => controller.abort()
  }, [project.id])

  const handleExportXml = async () => {
    if (xmlExporting) {
      return
    }
    setXmlExporting(true)
    setXmlError('')
    try {
      const result = await exportProjectXml(project.id)
      setXmlResult(result)
    } catch (err) {
      setXmlError(
        err instanceof Error ? err.message : 'Failed to export Premiere Pro XML.',
      )
    } finally {
      setXmlExporting(false)
    }
  }

  const handleExportJson = async () => {
    if (jsonExporting) {
      return
    }
    setJsonExporting(true)
    setJsonError('')
    try {
      const result = await exportProjectJson(project.id)
      setJsonResult(result)
    } catch (err) {
      setJsonError(
        err instanceof Error ? err.message : 'Failed to export JSON backup.',
      )
    } finally {
      setJsonExporting(false)
    }
  }

  const handleExportMp4 = async () => {
    if (mp4Exporting || wavExporting) {
      return
    }
    setMp4Exporting(true)
    setMp4Error('')
    try {
      const result = await exportProjectMp4(project.id)
      setMp4Result(result)
    } catch (err) {
      setMp4Error(
        err instanceof Error ? err.message : 'Failed to render edited MP4.',
      )
    } finally {
      setMp4Exporting(false)
    }
  }

  const handleExportWav = async () => {
    if (wavExporting || mp4Exporting) {
      return
    }
    setWavExporting(true)
    setWavError('')
    try {
      const result = await exportProjectWav(project.id)
      setWavResult(result)
    } catch (err) {
      setWavError(
        err instanceof Error ? err.message : 'Failed to render edited WAV.',
      )
    } finally {
      setWavExporting(false)
    }
  }

  const summary = timeline?.summary ?? null
  const isVfr = Boolean(project?.metadata?.is_vfr)

  return (
    <main className="cs-export-page">
      <header className="cs-editor-topbar">
        <div className="cs-editor-title-group">
          <button
            type="button"
            className="cs-button cs-button-sm"
            onClick={onBackToEditor}
          >
            ← Back to Editor
          </button>
          <button
            type="button"
            className="cs-button cs-button-sm"
            onClick={onBackToHome}
          >
            Home
          </button>
          <div>
            <h1 className="cs-editor-title">Export · {project.source_filename}</h1>
            <p className="cs-subtitle">
              CutSense AI · Phase 8 Premiere Pro XML, JSON Backup &amp; FFmpeg
              MP4/WAV Rendering
            </p>
          </div>
        </div>
      </header>

      {loadError && (
        <div className="cs-banner cs-banner-error cs-export-alert" role="alert">
          {loadError}
        </div>
      )}

      {isVfr && (
        <div className="cs-banner cs-banner-warn cs-export-alert" role="alert">
          <strong>Variable Frame Rate (VFR) detected.</strong>{' '}
          Premiere Pro may experience slight audio/video drift on VFR footage. After
          importing the XML, verify sync — or use the re-encoded MP4 export below.
        </div>
      )}

      <section className="cs-summary-strip" aria-label="Export summary">
        <div className="cs-stat-card cs-stat-keep">
          <span className="cs-stat-label">Keep Clips</span>
          <span className="cs-stat-value">
            {loading || !summary ? '—' : summary.keep_count}
          </span>
          <span className="cs-stat-sub">
            {summary ? `${summary.keep_duration.toFixed(2)}s kept` : 'Loading…'}
          </span>
        </div>
        <div className="cs-stat-card cs-stat-review">
          <span className="cs-stat-label">Review Clips (with Markers)</span>
          <span className="cs-stat-value">
            {loading || !summary ? '—' : summary.review_count}
          </span>
          <span className="cs-stat-sub">
            {summary
              ? `${summary.review_duration.toFixed(2)}s flagged`
              : 'Loading…'}
          </span>
        </div>
        <div className="cs-stat-card cs-stat-delete">
          <span className="cs-stat-label">Deleted Clips Removed</span>
          <span className="cs-stat-value">
            {loading || !summary ? '—' : summary.delete_count}
          </span>
          <span className="cs-stat-sub">
            {summary
              ? `${summary.time_saved_seconds.toFixed(2)}s cut`
              : 'Loading…'}
          </span>
        </div>
        <div className="cs-stat-card">
          <span className="cs-stat-label">Estimated Output</span>
          <span className="cs-stat-value">
            {loading || !summary
              ? '—'
              : `${summary.estimated_output_duration.toFixed(2)}s`}
          </span>
          <span className="cs-stat-sub">
            {timeline ? `${timeline.fps} fps sequence` : 'Loading…'}
          </span>
        </div>
      </section>

      <div className="cs-export-grid">
        <section className="cs-panel cs-export-card">
          <div className="cs-result-header">
            <h2 className="cs-panel-title">Premiere Pro XML (.xml)</h2>
            <span className="cs-pill cs-pill-accent">FCP7 xmeml v4</span>
          </div>
          <p className="cs-panel-desc">
            Exports an editable Premiere Pro sequence with linked video &amp; audio
            tracks, integer frame cuts, single master clip reference, and yellow
            REVIEW markers. Your original video file is never modified.
          </p>

          <div className="cs-export-actions">
            <button
              type="button"
              className="cs-button cs-button-primary"
              onClick={handleExportXml}
              disabled={xmlExporting || loading}
            >
              {xmlExporting
                ? 'Generating XML…'
                : 'Export Premiere Pro XML (.xml)'}
            </button>

            {xmlResult && (
              <a
                href={getExportDownloadUrl(xmlResult.download_url)}
                download={xmlResult.filename}
                className="cs-button cs-button-accent cs-download-link"
              >
                Download .xml
              </a>
            )}
          </div>

          {xmlError && (
            <div className="cs-banner cs-banner-error" role="alert">
              {xmlError}
            </div>
          )}

          {xmlResult && (
            <div className="cs-export-result">
              <div className="cs-banner cs-banner-success" role="status">
                Ready: <strong>{xmlResult.filename}</strong>
              </div>
              <div className="cs-grid">
                <div className="cs-row">
                  <span className="cs-label">Exported Clips</span>
                  <span className="cs-value">{xmlResult.clip_count}</span>
                </div>
                <div className="cs-row">
                  <span className="cs-label">Deleted Segments Removed</span>
                  <span className="cs-value">{xmlResult.deleted_segment_count}</span>
                </div>
                <div className="cs-row">
                  <span className="cs-label">REVIEW Markers</span>
                  <span className="cs-value">{xmlResult.review_marker_count}</span>
                </div>
                <div className="cs-row">
                  <span className="cs-label">Rate (Timebase / NTSC)</span>
                  <span className="cs-value">
                    {xmlResult.timebase} / {xmlResult.ntsc ? 'TRUE' : 'FALSE'}
                  </span>
                </div>
                <div className="cs-row">
                  <span className="cs-label">Sequence Duration</span>
                  <span className="cs-value">
                    {xmlResult.sequence_duration_seconds.toFixed(2)}s (
                    {xmlResult.sequence_duration_frames} frames)
                  </span>
                </div>
              </div>

              {xmlResult.warnings?.length > 0 && (
                <div className="cs-banner cs-banner-warn" role="alert">
                  {xmlResult.warnings.map((w, idx) => (
                    <div key={idx}>{w}</div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="cs-import-steps">
            <h3 className="cs-import-title">Import into Adobe Premiere Pro</h3>
            <ol>
              <li>Open Premiere Pro and open (or create) your project.</li>
              <li>
                Go to <strong>File &gt; Import…</strong> and select the downloaded{' '}
                <code>.xml</code> file.
              </li>
              <li>
                Double-click the imported <strong>CutSense AI</strong> sequence in
                your Project Bin to review cuts and markers.
              </li>
            </ol>
          </div>
        </section>

        <div className="cs-export-side">
          <section className="cs-panel cs-export-card">
            <div className="cs-result-header">
              <h2 className="cs-panel-title">Export Edited MP4 (.mp4)</h2>
              <span className="cs-pill cs-pill-ok">FFmpeg H.264/AAC</span>
            </div>
            <p className="cs-panel-desc">
              Renders a standalone cut video directly on your PC keeping all{' '}
              <code>KEEP</code> and <code>REVIEW</code> segments. Original source
              media is never modified.
            </p>
            <div className="cs-export-actions">
              <button
                type="button"
                className="cs-button cs-button-primary"
                onClick={handleExportMp4}
                disabled={mp4Exporting || wavExporting || loading}
              >
                {mp4Exporting
                  ? 'Rendering MP4 with FFmpeg…'
                  : 'Export Edited MP4 (.mp4)'}
              </button>

              {mp4Result && (
                <a
                  href={getExportDownloadUrl(mp4Result.download_url)}
                  download={mp4Result.filename}
                  className="cs-button cs-button-accent cs-download-link"
                >
                  Download .mp4
                </a>
              )}
            </div>

            {mp4Exporting && (
              <p className="cs-loading-note" role="status">
                Rendering MP4 with FFmpeg… This may take a moment for longer or
                high-resolution videos.
              </p>
            )}

            {mp4Error && (
              <div className="cs-banner cs-banner-error" role="alert">
                {mp4Error}
              </div>
            )}

            {mp4Result && (
              <div className="cs-export-result">
                <div className="cs-banner cs-banner-success" role="status">
                  Ready: <strong>{mp4Result.filename}</strong>
                </div>
                <div className="cs-grid">
                  <div className="cs-row">
                    <span className="cs-label">Clips Rendered</span>
                    <span className="cs-value">{mp4Result.clip_count}</span>
                  </div>
                  <div className="cs-row">
                    <span className="cs-label">Edited Duration</span>
                    <span className="cs-value">
                      {mp4Result.sequence_duration_seconds.toFixed(2)}s
                    </span>
                  </div>
                  <div className="cs-row">
                    <span className="cs-label">File Size</span>
                    <span className="cs-value">
                      {formatBytes(mp4Result.file_size_bytes)}
                    </span>
                  </div>
                </div>
              </div>
            )}
          </section>

          <section className="cs-panel cs-export-card">
            <div className="cs-result-header">
              <h2 className="cs-panel-title">Export Edited WAV (.wav)</h2>
              <span className="cs-pill cs-pill-info">48 kHz PCM</span>
            </div>
            <p className="cs-panel-desc">
              Renders an edited 48 kHz, 16-bit PCM WAV audio track with deleted
              silences removed (great for podcasts and voiceover cleanup).
            </p>
            <div className="cs-export-actions">
              <button
                type="button"
                className="cs-button"
                onClick={handleExportWav}
                disabled={wavExporting || mp4Exporting || loading}
              >
                {wavExporting
                  ? 'Rendering WAV with FFmpeg…'
                  : 'Export Edited WAV (.wav)'}
              </button>

              {wavResult && (
                <a
                  href={getExportDownloadUrl(wavResult.download_url)}
                  download={wavResult.filename}
                  className="cs-button cs-button-primary cs-download-link"
                >
                  Download .wav
                </a>
              )}
            </div>

            {wavExporting && (
              <p className="cs-loading-note" role="status">
                Rendering WAV with FFmpeg…
              </p>
            )}

            {wavError && (
              <div className="cs-banner cs-banner-error" role="alert">
                {wavError}
              </div>
            )}

            {wavResult && (
              <div className="cs-export-result">
                <div className="cs-banner cs-banner-success" role="status">
                  Ready: <strong>{wavResult.filename}</strong>
                </div>
                <div className="cs-grid">
                  <div className="cs-row">
                    <span className="cs-label">Edited Duration</span>
                    <span className="cs-value">
                      {wavResult.sequence_duration_seconds.toFixed(2)}s
                    </span>
                  </div>
                  <div className="cs-row">
                    <span className="cs-label">File Size</span>
                    <span className="cs-value">
                      {formatBytes(wavResult.file_size_bytes)}
                    </span>
                  </div>
                </div>
              </div>
            )}
          </section>

          <section className="cs-panel cs-export-card">
            <div className="cs-result-header">
              <h2 className="cs-panel-title">Analysis JSON (.json)</h2>
              <span className="cs-pill cs-pill-muted">Backup</span>
            </div>
            <p className="cs-panel-desc">
              Save a portable local JSON backup containing project metadata,
              transcription info, and your current timeline decisions (without OS
              file paths).
            </p>
            <div className="cs-export-actions">
              <button
                type="button"
                className="cs-button"
                onClick={handleExportJson}
                disabled={jsonExporting || loading}
              >
                {jsonExporting
                  ? 'Exporting JSON…'
                  : 'Export Analysis JSON (.json)'}
              </button>

              {jsonResult && (
                <a
                  href={getExportDownloadUrl(jsonResult.download_url)}
                  download={jsonResult.filename}
                  className="cs-button cs-button-primary cs-download-link"
                >
                  Download .json
                </a>
              )}
            </div>

            {jsonError && (
              <div className="cs-banner cs-banner-error" role="alert">
                {jsonError}
              </div>
            )}

            {jsonResult && (
              <div className="cs-banner cs-banner-success" role="status">
                Ready: <strong>{jsonResult.filename}</strong> (
                {jsonResult.clip_count} kept/review clips,{' '}
                {jsonResult.deleted_segment_count} deleted)
              </div>
            )}
          </section>
        </div>
      </div>
    </main>
  )
}

export default ExportPage
