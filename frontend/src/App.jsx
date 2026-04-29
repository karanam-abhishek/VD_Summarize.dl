import { Routes, Route, Navigate } from 'react-router-dom';
import Dashboard from './Dashboard';
import Auth from './Auth';

const PrivateRoute = ({ children }) => {
  const user = localStorage.getItem('user');
  return user ? children : <Navigate to="/auth" />;
};

const PublicRoute = ({ children }) => {
  const user = localStorage.getItem('user');
  return !user ? children : <Navigate to="/" />;
};

export default function App() {
  return (
    <Routes>
      <Route path="/auth" element={<PublicRoute><Auth /></PublicRoute>} />
      <Route path="/" element={<PrivateRoute><Dashboard /></PrivateRoute>} />
      <Route path="*" element={<Navigate to="/" />} />
    </Routes>
  );
}
