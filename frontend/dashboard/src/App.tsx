import { createBrowserRouter, Navigate, RouterProvider } from 'react-router-dom'
import Layout from './components/Layout'
import Health from './pages/Health'
import JobDetail from './pages/JobDetail'
import Jobs from './pages/Jobs'

const router = createBrowserRouter([
  {
    path: '/',
    element: <Layout />,
    children: [
      { index: true, element: <Navigate to="/jobs" replace /> },
      { path: 'jobs', element: <Jobs /> },
      { path: 'jobs/:jobId', element: <JobDetail /> },
      { path: 'health', element: <Health /> },
    ],
  },
])

export default function App() {
  return <RouterProvider router={router} />
}
