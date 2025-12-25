"""
Integration tests for Google OAuth functionality
"""
import pytest
from unittest.mock import Mock, patch, AsyncMock
from fastapi import Request
from sqlalchemy.orm import Session

from auth import GoogleOAuthService, AuthenticationError
from database import User
from tests.test_auth_properties import test_database


class TestGoogleOAuthIntegration:
    """Test Google OAuth integration"""
    
    def test_oauth_configuration_check(self):
        """Test OAuth configuration detection"""
        # Test when not configured
        with patch('auth.oauth_configured', False):
            with patch('auth.google_oauth', None):
                assert not GoogleOAuthService.is_configured()
        
        # Test when configured
        with patch('auth.oauth_configured', True):
            with patch('auth.google_oauth', Mock()):
                assert GoogleOAuthService.is_configured()
    
    def test_oauth_not_configured_error(self):
        """Test error handling when OAuth is not configured"""
        with patch('auth.oauth_configured', False):
            with patch('auth.google_oauth', None):
                request = Mock(spec=Request)
                
                with pytest.raises(AuthenticationError, match="not configured"):
                    GoogleOAuthService.get_authorization_url(request)
    
    @pytest.mark.asyncio
    async def test_oauth_callback_success(self):
        """Test successful OAuth callback handling"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Mock OAuth token response
                mock_token = {
                    'userinfo': {
                        'email': 'test@example.com',
                        'sub': 'google_user_123',
                        'name': 'Test User',
                        'picture': 'https://example.com/photo.jpg',
                        'email_verified': True
                    }
                }
                
                # Mock request
                request = Mock(spec=Request)
                
                # Mock the OAuth service
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=mock_token)
                        
                        # Mock allowed emails
                        with patch('auth.ALLOWED_EMAILS', ['test@example.com']):
                            user = await GoogleOAuthService.handle_callback(request, db)
                        
                        # Verify user was created correctly
                        assert user is not None
                        assert user.email == 'test@example.com'
                        assert user.google_id == 'google_user_123'
                        assert user.is_active is True
                        assert user.last_login is not None
                        
                        # Verify user exists in database
                        db_user = db.query(User).filter(User.email == 'test@example.com').first()
                        assert db_user is not None
                        assert db_user.google_id == 'google_user_123'
                
            finally:
                db.close()
    
    @pytest.mark.asyncio
    async def test_oauth_callback_unauthorized_email(self):
        """Test OAuth callback with unauthorized email"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Mock OAuth token response
                mock_token = {
                    'userinfo': {
                        'email': 'unauthorized@example.com',
                        'sub': 'google_user_123',
                        'name': 'Unauthorized User'
                    }
                }
                
                request = Mock(spec=Request)
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=mock_token)
                        
                        # Set allowed emails that don't include the test email
                        with patch('auth.ALLOWED_EMAILS', ['allowed@example.com']):
                            with pytest.raises(AuthenticationError, match="not authorized"):
                                await GoogleOAuthService.handle_callback(request, db)
                
            finally:
                db.close()
    
    @pytest.mark.asyncio
    async def test_oauth_callback_no_email(self):
        """Test OAuth callback when no email is provided"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Mock OAuth token response without email
                mock_token = {
                    'userinfo': {
                        'sub': 'google_user_123',
                        'name': 'Test User'
                        # No email field
                    }
                }
                
                request = Mock(spec=Request)
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=mock_token)
                        
                        with pytest.raises(AuthenticationError, match="No email address"):
                            await GoogleOAuthService.handle_callback(request, db)
                
            finally:
                db.close()
    
    @pytest.mark.asyncio
    async def test_oauth_callback_existing_user_update(self):
        """Test OAuth callback with existing user"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create existing user without Google ID
                existing_user = User(
                    email='existing@example.com',
                    is_active=True
                )
                db.add(existing_user)
                db.commit()
                db.refresh(existing_user)
                
                # Mock OAuth token response
                mock_token = {
                    'userinfo': {
                        'email': 'existing@example.com',
                        'sub': 'google_user_456',
                        'name': 'Existing User'
                    }
                }
                
                request = Mock(spec=Request)
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=mock_token)
                        
                        with patch('auth.ALLOWED_EMAILS', ['existing@example.com']):
                            user = await GoogleOAuthService.handle_callback(request, db)
                        
                        # Verify existing user was updated
                        assert user.id == existing_user.id
                        assert user.google_id == 'google_user_456'
                        assert user.is_active is True
                
            finally:
                db.close()
    
    def test_oauth_user_info_extraction(self):
        """Test user info extraction from OAuth token"""
        # Test with userinfo in token
        token_with_userinfo = {
            'userinfo': {
                'email': 'test@example.com',
                'sub': 'google_123',
                'name': 'Test User',
                'picture': 'https://example.com/photo.jpg',
                'email_verified': True
            }
        }
        
        user_info = GoogleOAuthService.get_oauth_user_info(token_with_userinfo)
        assert user_info['email'] == 'test@example.com'
        assert user_info['google_id'] == 'google_123'
        assert user_info['name'] == 'Test User'
        assert user_info['email_verified'] is True
        
        # Test with id_token fallback
        token_with_id_token = {
            'id_token': {
                'email': 'test2@example.com',
                'sub': 'google_456',
                'name': 'Test User 2'
            }
        }
        
        user_info = GoogleOAuthService.get_oauth_user_info(token_with_id_token)
        assert user_info['email'] == 'test2@example.com'
        assert user_info['google_id'] == 'google_456'
        assert user_info['name'] == 'Test User 2'


if __name__ == "__main__":
    pytest.main([__file__, "-v"])