import { useState } from 'react'
import EditorPage from './pages/EditorPage'
import ExportPage from './pages/ExportPage'
import HomePage from './pages/HomePage'
import './styles/app.css'

function App() {
  const [view, setView] = useState('home')
  const [activeProject, setActiveProject] = useState(null)

  if (view === 'export' && activeProject) {
    return (
      <ExportPage
        project={activeProject}
        onBackToEditor={() => setView('editor')}
        onBackToHome={() => {
          setView('home')
          setActiveProject(null)
        }}
      />
    )
  }

  if (view === 'editor' && activeProject) {
    return (
      <EditorPage
        project={activeProject}
        onBack={() => {
          setView('home')
          setActiveProject(null)
        }}
        onOpenExport={(project) => {
          setActiveProject(project)
          setView('export')
        }}
      />
    )
  }

  return (
    <HomePage
      onOpenEditor={(project) => {
        setActiveProject(project)
        setView('editor')
      }}
    />
  )
}

export default App
