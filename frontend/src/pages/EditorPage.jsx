import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import TimelineWaveform from '../components/TimelineWaveform'
import {
  getProjectAudioUrl,
  getProjectVideoUrl,
  getTimeline,
  resetTimeline,
  saveTimeline,
} from '../services/api'

const DRIFT_THRESHOLD_SECONDS = 0.15
const MAX_HISTORY_STATES = 50
const MIN_SPLIT_MARGIN_SECONDS = 0.1

function formatTimeMs(seconds) {
  if (typeof seconds !== 'number' || Number.isNaN(seconds) || seconds < 0) {
    return '00:00.00'
  }
  const mins = Math.floor(seconds / 60)
  const secs = Math.floor(seconds % 60)
  const cs = Math.floor((seconds - Math.floor(seconds)) * 100)
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${String(cs).padStart(2, '0')}`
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

function findSegmentAtTime(segments, time) {
  if (!segments.length) {
    return null
  }
  const exact = segments.find((seg) => time >= seg.start && time < seg.end)
  if (exact) {
    return exact
  }
  const last = segments[segments.length - 1]
  if (time >= last.start && time <= last.end + 0.05) {
    return last
  }
  return null
}

function toFrame(seconds, fps) {
  const safeFps = fps > 0 ? fps : 30
  return Math.max(0, Math.round(seconds * safeFps))
}

function normalizeClientSegments(rawSegments, fps) {
  const sorted = [...rawSegments].sort((a, b) => a.start - b.start || a.end - b.end)
  let prevEndFrame = null
  return sorted.map((seg, index) => {
    const start = Number(seg.start.toFixed(3))
    const end = Number(seg.end.toFixed(3))
    const duration = Number((end - start).toFixed(3))
    const startFrame = prevEndFrame !== null ? prevEndFrame : toFrame(start, fps)
    const endFrame = Math.max(startFrame, toFrame(end, fps))
    prevEndFrame = endFrame
    return {
      ...seg,
      id: index + 1,
      start,
      end,
      duration,
      start_frame: startFrame,
      end_frame: endFrame,
    }
  })
}

function computeSummary(segments) {
  const keepDuration = Number(
    segments
      .filter((s) => s.decision === 'KEEP')
      .reduce((acc, s) => acc + s.duration, 0)
      .toFixed(3),
  )
  const deleteDuration = Number(
    segments
      .filter((s) => s.decision === 'DELETE')
      .reduce((acc, s) => acc + s.duration, 0)
      .toFixed(3),
  )
  const reviewDuration = Number(
    segments
      .filter((s) => s.decision === 'REVIEW')
      .reduce((acc, s) => acc + s.duration, 0)
      .toFixed(3),
  )
  const totalDuration = Number(
    segments.reduce((acc, s) => acc + s.duration, 0).toFixed(3),
  )
  return {
    total_duration: totalDuration,
    keep_duration: keepDuration,
    delete_duration: deleteDuration,
    review_duration: reviewDuration,
    estimated_output_duration: Number((keepDuration + reviewDuration).toFixed(3)),
    time_saved_seconds: deleteDuration,
    segment_count: segments.length,
    keep_count: segments.filter((s) => s.decision === 'KEEP').length,
    delete_count: segments.filter((s) => s.decision === 'DELETE').length,
    review_count: segments.filter((s) => s.decision === 'REVIEW').length,
  }
}

function EditorPage({ project, onBack, onOpenExport }) {
  const videoRef = useRef(null)
  const wsRef = useRef(null)

  const [fps, setFps] = useState(project?.metadata?.fps || 30)
  const [hasManualEdits, setHasManualEdits] = useState(false)
  const [history, setHistory] = useState({ past: [], present: [], future: [] })
  const [isDirty, setIsDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [resetting, setResetting] = useState(false)
  const [confirmingReset, setConfirmingReset] = useState(false)
  const [confirmingExport, setConfirmingExport] = useState(false)
  const [saveMessage, setSaveMessage] = useState('')
  const [actionError, setActionError] = useState('')

  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [videoError, setVideoError] = useState('')

  const [isPlaying, setIsPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(project?.metadata?.duration_seconds ?? 0)
  const [zoom, setZoom] = useState(40)
  const [selectedSegmentId, setSelectedSegmentId] = useState(null)

  const videoUrl = useMemo(() => getProjectVideoUrl(project.id), [project.id])
  const audioUrl = useMemo(() => getProjectAudioUrl(project.id), [project.id])

  const segments = history.present
  const summary = useMemo(() => computeSummary(segments), [segments])
  const showTranscript = useMemo(
    () => segments.some((seg) => Boolean(seg.transcript)),
    [segments],
  )

  useEffect(() => {
    const controller = new AbortController()
    getTimeline(project.id, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setFps(data.fps || 30)
          setDuration(data.total_duration || project?.metadata?.duration_seconds || 0)
          setHasManualEdits(Boolean(data.has_manual_edits))
          setHistory({
            past: [],
            present: Array.isArray(data.segments) ? data.segments : [],
            future: [],
          })
          setIsDirty(false)
          setSelectedSegmentId(data.segments?.[0]?.id ?? null)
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
            : 'Could not load timeline for this project.',
        )
        setLoading(false)
      })

    return () => {
      controller.abort()
    }
  }, [project.id, project?.metadata?.duration_seconds])

  const activeSegment = useMemo(
    () => findSegmentAtTime(segments, currentTime),
    [segments, currentTime],
  )
  const selectedSegment = useMemo(() => {
    if (selectedSegmentId != null) {
      const found = segments.find((seg) => seg.id === selectedSegmentId)
      if (found) {
        return found
      }
    }
    return activeSegment ?? segments[0] ?? null
  }, [segments, selectedSegmentId, activeSegment])

  const highlightedSegmentId = activeSegment?.id ?? selectedSegment?.id ?? null
  const selectedIndex = selectedSegment
    ? segments.findIndex((seg) => seg.id === selectedSegment.id)
    : -1

  const canSplit = Boolean(
    selectedSegment &&
      currentTime >= selectedSegment.start + MIN_SPLIT_MARGIN_SECONDS &&
      currentTime <= selectedSegment.end - MIN_SPLIT_MARGIN_SECONDS,
  )
  const canMergeNext = selectedIndex >= 0 && selectedIndex < segments.length - 1
  const canUndo = history.past.length > 0
  const canRedo = history.future.length > 0

  const commitSegments = useCallback((nextSegments, nextSelectedId) => {
    setHistory((prev) => {
      const updatedPast = [...prev.past, prev.present].slice(-MAX_HISTORY_STATES)
      return {
        past: updatedPast,
        present: nextSegments,
        future: [],
      }
    })
    if (nextSelectedId !== undefined) {
      setSelectedSegmentId(nextSelectedId)
    }
    setIsDirty(true)
    setSaveMessage('')
    setActionError('')
  }, [])

  const handleSetDecision = useCallback(
    (segmentId, decision) => {
      const target = segments.find((seg) => seg.id === segmentId)
      if (!target || target.decision === decision) {
        return
      }
      const next = segments.map((seg) =>
        seg.id === segmentId
          ? {
              ...seg,
              decision,
              user_modified: true,
              reason: `Marked ${decision} by user`,
            }
          : seg,
      )
      commitSegments(next, segmentId)
    },
    [segments, commitSegments],
  )

  const handleSplitAtPlayhead = useCallback(() => {
    if (!selectedSegment || !canSplit) {
      return
    }
    const splitTime = Number(currentTime.toFixed(3))
    const left = {
      ...selectedSegment,
      end: splitTime,
      reason: 'Split manually by user',
      user_modified: true,
    }
    const right = {
      ...selectedSegment,
      start: splitTime,
      transcript: '',
      reason: 'Split manually by user',
      user_modified: true,
    }
    const next = normalizeClientSegments(
      [
        ...segments.slice(0, selectedIndex),
        left,
        right,
        ...segments.slice(selectedIndex + 1),
      ],
      fps,
    )
    commitSegments(next, selectedIndex + 1)
  }, [selectedSegment, canSplit, currentTime, segments, selectedIndex, fps, commitSegments])

  const handleMergeWithNext = useCallback(() => {
    if (!canMergeNext || !selectedSegment) {
      return
    }
    const nxt = segments[selectedIndex + 1]
    const combinedTranscript = [selectedSegment.transcript, nxt.transcript]
      .map((t) => (t || '').trim())
      .filter(Boolean)
      .join(' ')

    const merged = {
      ...selectedSegment,
      end: nxt.end,
      rms_db: Number((((selectedSegment.rms_db ?? -100) + (nxt.rms_db ?? -100)) / 2).toFixed(2)),
      transcript: combinedTranscript,
      reason: 'Merged manually by user',
      user_modified: true,
    }
    const next = normalizeClientSegments(
      [
        ...segments.slice(0, selectedIndex),
        merged,
        ...segments.slice(selectedIndex + 2),
      ],
      fps,
    )
    commitSegments(next, selectedIndex + 1)
  }, [canMergeNext, selectedSegment, segments, selectedIndex, fps, commitSegments])

  const handleUndo = useCallback(() => {
    setHistory((prev) => {
      if (prev.past.length === 0) {
        return prev
      }
      const previous = prev.past[prev.past.length - 1]
      return {
        past: prev.past.slice(0, -1),
        present: previous,
        future: [prev.present, ...prev.future].slice(0, MAX_HISTORY_STATES),
      }
    })
    setIsDirty(true)
    setSaveMessage('')
    setActionError('')
  }, [])

  const handleRedo = useCallback(() => {
    setHistory((prev) => {
      if (prev.future.length === 0) {
        return prev
      }
      const next = prev.future[0]
      return {
        past: [...prev.past, prev.present].slice(-MAX_HISTORY_STATES),
        present: next,
        future: prev.future.slice(1),
      }
    })
    setIsDirty(true)
    setSaveMessage('')
    setActionError('')
  }, [])

  const handleSave = useCallback(async () => {
    if (saving || segments.length === 0) {
      return
    }
    setSaving(true)
    setActionError('')
    setSaveMessage('')
    try {
      const saved = await saveTimeline(project.id, segments)
      setFps(saved.fps || fps)
      setHasManualEdits(Boolean(saved.has_manual_edits))
      setHistory((prev) => ({
        past: prev.past,
        present: saved.segments,
        future: [],
      }))
      setIsDirty(false)
      setSaveMessage('Decisions saved locally.')
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : 'Failed to save timeline decisions.',
      )
    } finally {
      setSaving(false)
    }
  }, [saving, segments, project.id, fps])

  const handleConfirmReset = useCallback(async () => {
    if (resetting) {
      return
    }
    setResetting(true)
    setActionError('')
    setSaveMessage('')
    try {
      const restored = await resetTimeline(project.id)
      setFps(restored.fps || fps)
      setHasManualEdits(false)
      setHistory({ past: [], present: restored.segments, future: [] })
      setSelectedSegmentId(restored.segments?.[0]?.id ?? null)
      setIsDirty(false)
      setConfirmingReset(false)
      setSaveMessage('Timeline reset to original AI suggestions.')
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : 'Failed to reset timeline decisions.',
      )
    } finally {
      setResetting(false)
    }
  }, [resetting, project.id, fps])

  const handleSaveAndExport = useCallback(async () => {
    if (saving || segments.length === 0) {
      return
    }
    setSaving(true)
    setActionError('')
    setSaveMessage('')
    try {
      const saved = await saveTimeline(project.id, segments)
      setFps(saved.fps || fps)
      setHasManualEdits(Boolean(saved.has_manual_edits))
      setHistory((prev) => ({
        past: prev.past,
        present: saved.segments,
        future: [],
      }))
      setIsDirty(false)
      setConfirmingExport(false)
      onOpenExport?.(project)
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : 'Failed to save timeline decisions.',
      )
    } finally {
      setSaving(false)
    }
  }, [saving, segments, project, fps, onOpenExport])

  const handleExportClick = useCallback(() => {
    if (!onOpenExport) {
      return
    }
    if (isDirty) {
      setConfirmingExport(true)
      return
    }
    onOpenExport(project)
  }, [isDirty, onOpenExport, project])

  const syncVideoToTime = useCallback((time) => {
    const video = videoRef.current
    if (!video || typeof time !== 'number' || Number.isNaN(time)) {
      return
    }
    try {
      video.currentTime = time
    } catch {
      // Ignore seeking before video metadata finishes loading.
    }
  }, [])

  const handleReady = useCallback((wsDuration) => {
    if (typeof wsDuration === 'number' && wsDuration > 0) {
      setDuration(wsDuration)
    }
  }, [])

  const handleTimeUpdate = useCallback(
    (time) => {
      setCurrentTime(time)
      const video = videoRef.current
      if (video && Math.abs(video.currentTime - time) > DRIFT_THRESHOLD_SECONDS) {
        syncVideoToTime(time)
      }
    },
    [syncVideoToTime],
  )

  const handleSeeking = useCallback(
    (time) => {
      setCurrentTime(time)
      syncVideoToTime(time)
    },
    [syncVideoToTime],
  )

  const handlePlayChange = useCallback(
    (playing) => {
      setIsPlaying(playing)
      const video = videoRef.current
      const ws = wsRef.current
      if (!video) {
        return
      }
      if (ws) {
        syncVideoToTime(ws.getCurrentTime())
      }
      if (playing) {
        video.play().catch(() => {
          // Video preview may fail on unsupported codecs while WAV continues.
        })
      } else {
        video.pause()
      }
    },
    [syncVideoToTime],
  )

  const handleSelectRegion = useCallback(
    (segId, start) => {
      setSelectedSegmentId(segId)
      setCurrentTime(start)
      syncVideoToTime(start)
    },
    [syncVideoToTime],
  )

  const handleRowClick = useCallback(
    (seg) => {
      setSelectedSegmentId(seg.id)
      const ws = wsRef.current
      if (ws) {
        ws.setTime(seg.start)
      }
      setCurrentTime(seg.start)
      syncVideoToTime(seg.start)
    },
    [syncVideoToTime],
  )

  const handleTogglePlay = useCallback(() => {
    wsRef.current?.playPause()
  }, [])

  // Keyboard shortcuts: Space, Ctrl+Z, Ctrl+Y (or Ctrl+Shift+Z), K, D, R.
  const shortcutRef = useRef({})
  useEffect(() => {
    shortcutRef.current = {
      handleUndo,
      handleRedo,
      handleSetDecision,
      selectedSegmentId: selectedSegment?.id ?? null,
    }
  }, [handleUndo, handleRedo, handleSetDecision, selectedSegment])

  useEffect(() => {
    const handleKeyDown = (event) => {
      const target = event.target
      const tag = target?.tagName
      const isTyping =
        tag === 'INPUT' ||
        tag === 'TEXTAREA' ||
        tag === 'SELECT' ||
        target?.isContentEditable
      if (isTyping) {
        return
      }

      if (event.ctrlKey || event.metaKey) {
        const key = event.key.toLowerCase()
        if (key === 'z' && !event.shiftKey) {
          event.preventDefault()
          shortcutRef.current.handleUndo?.()
        } else if (key === 'y' || (key === 'z' && event.shiftKey)) {
          event.preventDefault()
          shortcutRef.current.handleRedo?.()
        }
        return
      }

      if (event.code === 'Space') {
        if (tag === 'BUTTON') {
          return
        }
        event.preventDefault()
        wsRef.current?.playPause()
        return
      }

      const activeId = shortcutRef.current.selectedSegmentId
      if (activeId == null) {
        return
      }
      const key = event.key.toLowerCase()
      if (key === 'k') {
        event.preventDefault()
        shortcutRef.current.handleSetDecision?.(activeId, 'KEEP')
      } else if (key === 'd') {
        event.preventDefault()
        shortcutRef.current.handleSetDecision?.(activeId, 'DELETE')
      } else if (key === 'r') {
        event.preventDefault()
        shortcutRef.current.handleSetDecision?.(activeId, 'REVIEW')
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [])

  return (
    <main className="cs-editor">
      <header className="cs-editor-topbar">
        <div className="cs-editor-title-group">
          <button
            type="button"
            className="cs-button cs-button-sm"
            onClick={onBack}
          >
            ← Back to Home
          </button>
          <div>
            <h1 className="cs-editor-title">{project.source_filename}</h1>
            <p className="cs-subtitle">
              CutSense AI · Phase 6 Editor ({fps} fps frame-accurate timeline)
            </p>
          </div>
        </div>

        <div className="cs-topbar-status">
          <span
            className={`cs-pill ${
              isDirty
                ? 'cs-pill-amber'
                : hasManualEdits
                  ? 'cs-pill-accent'
                  : 'cs-pill-ok'
            }`}
          >
            {isDirty
              ? 'Unsaved changes'
              : hasManualEdits
                ? 'Saved (manual edits)'
                : 'Saved (AI defaults)'}
          </span>

          <button
            type="button"
            className="cs-button cs-button-sm"
            onClick={handleUndo}
            disabled={!canUndo}
            title="Undo (Ctrl+Z)"
          >
            Undo
          </button>
          <button
            type="button"
            className="cs-button cs-button-sm"
            onClick={handleRedo}
            disabled={!canRedo}
            title="Redo (Ctrl+Y)"
          >
            Redo
          </button>
          <button
            type="button"
            className="cs-button cs-button-sm cs-button-primary"
            onClick={handleSave}
            disabled={saving || loading || segments.length === 0}
          >
            {saving ? 'Saving…' : 'Save Decisions'}
          </button>
          <button
            type="button"
            className="cs-button cs-button-sm cs-button-danger-outline"
            onClick={() => setConfirmingReset(true)}
            disabled={resetting || loading || (!hasManualEdits && !isDirty)}
          >
            Reset to AI
          </button>
          {onOpenExport && (
            <button
              type="button"
              className="cs-button cs-button-sm cs-button-accent"
              onClick={handleExportClick}
              disabled={loading || segments.length === 0}
            >
              Export →
            </button>
          )}
        </div>
      </header>

      {confirmingExport && (
        <div className="cs-confirm-bar cs-confirm-bar-warn" role="alertdialog" aria-label="Unsaved changes before export">
          <span>
            You have unsaved timeline edits. Save them before exporting so your
            XML matches your latest changes?
          </span>
          <div className="cs-confirm-actions">
            <button
              type="button"
              className="cs-button cs-button-sm cs-button-primary"
              onClick={handleSaveAndExport}
              disabled={saving}
            >
              {saving ? 'Saving…' : 'Save & Go to Export'}
            </button>
            <button
              type="button"
              className="cs-button cs-button-sm"
              onClick={() => {
                setConfirmingExport(false)
                onOpenExport?.(project)
              }}
              disabled={saving}
            >
              Continue Without Saving
            </button>
            <button
              type="button"
              className="cs-button cs-button-sm"
              onClick={() => setConfirmingExport(false)}
              disabled={saving}
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {confirmingReset && (
        <div className="cs-confirm-bar" role="alertdialog" aria-label="Confirm reset">
          <span>
            Reset all manual decisions, splits, and merges back to the original AI
            suggestions?
          </span>
          <div className="cs-confirm-actions">
            <button
              type="button"
              className="cs-button cs-button-sm cs-button-danger"
              onClick={handleConfirmReset}
              disabled={resetting}
            >
              {resetting ? 'Resetting…' : 'Confirm Reset'}
            </button>
            <button
              type="button"
              className="cs-button cs-button-sm"
              onClick={() => setConfirmingReset(false)}
              disabled={resetting}
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {(loadError || actionError) && (
        <div className="cs-banner cs-banner-error cs-editor-alert" role="alert">
          {loadError || actionError}
        </div>
      )}

      {saveMessage && (
        <div className="cs-banner cs-banner-success cs-editor-alert" role="status">
          {saveMessage}
        </div>
      )}

      <section className="cs-editor-stage">
        <div className="cs-panel cs-video-panel">
          <div className="cs-video-wrap">
            <video
              ref={videoRef}
              className="cs-video-player"
              src={videoUrl}
              muted
              playsInline
              preload="metadata"
              onError={() =>
                setVideoError(
                  'Browser cannot decode this video preview codec. WaveSurfer audio playback still works normally.',
                )
              }
            />
          </div>
          {videoError && (
            <div className="cs-banner cs-banner-warn" role="alert">
              {videoError}
            </div>
          )}
          <p className="cs-editor-hint">
            Video preview is muted so WaveSurfer WAV playback stays the single audio
            source (zero echo).
          </p>
        </div>

        <div className="cs-panel cs-timeline-panel">
          <div className="cs-transport">
            <button
              type="button"
              className="cs-button cs-button-primary"
              onClick={handleTogglePlay}
            >
              {isPlaying ? 'Pause' : 'Play'}
            </button>

            <span className="cs-timecode" aria-live="off">
              {formatTimeMs(currentTime)} / {formatTimeMs(duration)}
            </span>

            <label className="cs-zoom-control">
              <span className="cs-field-label">Zoom: {zoom} px/s</span>
              <input
                type="range"
                min={10}
                max={200}
                step={5}
                value={zoom}
                onChange={(e) => setZoom(Number(e.target.value))}
                className="cs-zoom-slider"
              />
            </label>
          </div>

          <TimelineWaveform
            audioUrl={audioUrl}
            segments={segments}
            activeSegmentId={highlightedSegmentId}
            zoom={zoom}
            playerRef={wsRef}
            onReady={handleReady}
            onTimeUpdate={handleTimeUpdate}
            onPlayChange={handlePlayChange}
            onSeeking={handleSeeking}
            onSelectSegment={handleSelectRegion}
          />

          <div className="cs-legend">
            <span className="cs-legend-item">
              <span className="cs-swatch cs-swatch-keep" /> KEEP
            </span>
            <span className="cs-legend-item">
              <span className="cs-swatch cs-swatch-delete" /> DELETE
            </span>
            <span className="cs-legend-item">
              <span className="cs-swatch cs-swatch-review" /> REVIEW
            </span>
            <span className="cs-legend-note">
              <kbd>Space</kbd> Play · <kbd>K</kbd>/<kbd>D</kbd>/<kbd>R</kbd> Mark ·{' '}
              <kbd>Ctrl+Z</kbd>/<kbd>Ctrl+Y</kbd> Undo/Redo
            </span>
          </div>
        </div>
      </section>

      <section className="cs-summary-strip" aria-label="Edited output summary">
        <div className="cs-stat-card">
          <span className="cs-stat-label">Original Duration</span>
          <span className="cs-stat-value">{summary.total_duration.toFixed(2)}s</span>
          <span className="cs-stat-sub">{summary.segment_count} segments</span>
        </div>
        <div className="cs-stat-card cs-stat-keep">
          <span className="cs-stat-label">Edited Output (Keep + Review)</span>
          <span className="cs-stat-value">
            {summary.estimated_output_duration.toFixed(2)}s
          </span>
          <span className="cs-stat-sub">
            KEEP: {summary.keep_count} ({summary.keep_duration.toFixed(2)}s)
          </span>
        </div>
        <div className="cs-stat-card cs-stat-delete">
          <span className="cs-stat-label">Time Removed (Delete)</span>
          <span className="cs-stat-value">
            {summary.time_saved_seconds.toFixed(2)}s
          </span>
          <span className="cs-stat-sub">
            DELETE: {summary.delete_count} segments
          </span>
        </div>
        <div className="cs-stat-card cs-stat-review">
          <span className="cs-stat-label">Needs Review</span>
          <span className="cs-stat-value">{summary.review_duration.toFixed(2)}s</span>
          <span className="cs-stat-sub">
            REVIEW: {summary.review_count} segments
          </span>
        </div>
      </section>

      <section className="cs-panel cs-editor-segments" aria-label="Segment editor">
        <div className="cs-selected-toolbar">
          <div className="cs-selected-info">
            <h2 className="cs-panel-title">
              {selectedSegment
                ? `Selected Segment #${selectedSegment.id}`
                : `Segments (${segments.length})`}
            </h2>
            {selectedSegment && (
              <span className="cs-meta-chip">
                {formatTimeMs(selectedSegment.start)} →{' '}
                {formatTimeMs(selectedSegment.end)} · f
                {selectedSegment.start_frame}–{selectedSegment.end_frame}
              </span>
            )}
          </div>

          {selectedSegment && (
            <div className="cs-toolbar-actions">
              <button
                type="button"
                className={`cs-mini-btn cs-mini-keep ${
                  selectedSegment.decision === 'KEEP' ? 'is-active' : ''
                }`}
                onClick={() => handleSetDecision(selectedSegment.id, 'KEEP')}
              >
                Keep (K)
              </button>
              <button
                type="button"
                className={`cs-mini-btn cs-mini-delete ${
                  selectedSegment.decision === 'DELETE' ? 'is-active' : ''
                }`}
                onClick={() => handleSetDecision(selectedSegment.id, 'DELETE')}
              >
                Delete (D)
              </button>
              <button
                type="button"
                className={`cs-mini-btn cs-mini-review ${
                  selectedSegment.decision === 'REVIEW' ? 'is-active' : ''
                }`}
                onClick={() => handleSetDecision(selectedSegment.id, 'REVIEW')}
              >
                Review (R)
              </button>
              <span className="cs-toolbar-divider" aria-hidden="true" />
              <button
                type="button"
                className="cs-button cs-button-sm"
                onClick={handleSplitAtPlayhead}
                disabled={!canSplit}
                title="Requires playhead at least 0.1s inside the selected segment"
              >
                Split at Playhead
              </button>
              <button
                type="button"
                className="cs-button cs-button-sm"
                onClick={handleMergeWithNext}
                disabled={!canMergeNext}
              >
                Merge with Next
              </button>
            </div>
          )}
        </div>

        {loading ? (
          <p className="cs-loading-note" role="status">
            Loading frame-accurate timeline…
          </p>
        ) : segments.length === 0 ? (
          <div className="cs-empty-state">No segments available for editing.</div>
        ) : (
          <div className="cs-segment-table-wrap cs-editor-table-wrap">
            <table className="cs-segment-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Start</th>
                  <th>End</th>
                  <th>Frames</th>
                  <th>Duration</th>
                  <th>Type</th>
                  {showTranscript && <th>Transcript</th>}
                  <th>Decision</th>
                  <th>Quick Actions</th>
                  <th>Reason</th>
                </tr>
              </thead>
              <tbody>
                {segments.map((seg) => {
                  const isHighlighted = seg.id === highlightedSegmentId
                  return (
                    <tr
                      key={seg.id}
                      className={`cs-seg-row-clickable ${
                        isHighlighted ? 'cs-seg-row-active' : ''
                      }`}
                      onClick={() => handleRowClick(seg)}
                    >
                      <td className="cs-mono">
                        {seg.id}
                        {seg.user_modified && (
                          <span className="cs-edited-dot" title="Edited by user">
                            •
                          </span>
                        )}
                      </td>
                      <td className="cs-mono">{formatTimeMs(seg.start)}</td>
                      <td className="cs-mono">{formatTimeMs(seg.end)}</td>
                      <td className="cs-mono">
                        {seg.start_frame}–{seg.end_frame}
                      </td>
                      <td className="cs-mono">{seg.duration.toFixed(2)}s</td>
                      <td className="cs-seg-type">{seg.segment_type}</td>
                      {showTranscript && (
                        <td className="cs-seg-transcript">
                          {seg.transcript ? (
                            seg.transcript
                          ) : (
                            <span className="cs-muted-dash">—</span>
                          )}
                        </td>
                      )}
                      <td>
                        <span className={getDecisionClass(seg.decision)}>
                          {seg.decision}
                        </span>
                      </td>
                      <td>
                        <div className="cs-row-actions">
                          <button
                            type="button"
                            className={`cs-mini-btn cs-mini-keep ${
                              seg.decision === 'KEEP' ? 'is-active' : ''
                            }`}
                            onClick={(e) => {
                              e.stopPropagation()
                              setSelectedSegmentId(seg.id)
                              handleSetDecision(seg.id, 'KEEP')
                            }}
                          >
                            Keep
                          </button>
                          <button
                            type="button"
                            className={`cs-mini-btn cs-mini-delete ${
                              seg.decision === 'DELETE' ? 'is-active' : ''
                            }`}
                            onClick={(e) => {
                              e.stopPropagation()
                              setSelectedSegmentId(seg.id)
                              handleSetDecision(seg.id, 'DELETE')
                            }}
                          >
                            Delete
                          </button>
                          <button
                            type="button"
                            className={`cs-mini-btn cs-mini-review ${
                              seg.decision === 'REVIEW' ? 'is-active' : ''
                            }`}
                            onClick={(e) => {
                              e.stopPropagation()
                              setSelectedSegmentId(seg.id)
                              handleSetDecision(seg.id, 'REVIEW')
                            }}
                          >
                            Review
                          </button>
                        </div>
                      </td>
                      <td className="cs-seg-reason">{seg.reason}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  )
}

export default EditorPage
