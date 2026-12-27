import React, { lazy, Suspense } from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.jsx'
import './index.css'
import './lumiere/base.css'
import './lumiere/coque.css'
import './lumiere/connexion.css'
import './lumiere/guide.css'
import './lumiere/configuration.css'
import './lumiere/conversion.css'
import './lumiere/windows.css'

// Le guide (texte, captures, convertisseur) n'est téléchargé que sur `/?guide`.
const GuidePage = lazy(() => import('./guide/GuidePage.jsx'))
const showGuide = new URLSearchParams(window.location.search).has('guide')

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    {showGuide ? <Suspense fallback={null}><GuidePage /></Suspense> : <App />}
  </React.StrictMode>
)
