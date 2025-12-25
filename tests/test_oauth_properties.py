"""
Property-based tests for OAuth authentication system
Feature: docker-management-ui, Property 2: OAuth Authentication Flow
"""
import pytest
from hypothesis import given, strategies as st, settings
from datetime import datetime, timedelta
from contextlib import contextmanager
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from unittest.mock import Mock, patch, AsyncMock
from fastapi import Request

from database import Base, User, UserSession
from auth import GoogleOAuthService, AuthService, AuthenticationError
import auth


# Test database context manager
@contextmanager
def test_database():
    """Create a temporary in-memory test database"""
    try:
        # Create in-memory SQLite database
        engine = create_engine("sqlite:///:memory:", echo=False)
        Base.metadata.create_all(engine)
        TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        
        yield TestSessionLocal
    finally:
        # No cleanup needed for in-memory database
        pass


# Hypothesis strategies for generating test data
@st.composite
def valid_email(draw):
    """Generate valid email addresses"""
    username = draw(st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd'))))
    domain = draw(st.text(min_size=1, max_size=15, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd'))))
    tld = draw(st.sampled_from(['com', 'org', 'net', 'edu', 'gov']))
    return f"{username}@{domain}.{tld}"


@st.composite
def google_user_id(draw):
    """Generate Google user IDs"""
    return draw(st.text(min_size=10, max_size=30, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd'))))


@st.composite
def oauth_token_data(draw):
    """Generate OAuth token data"""
    email = draw(valid_email())
    google_id = draw(google_user_id())
    name = draw(st.text(min_size=1, max_size=50, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Pc'))))
    picture_url = f"https://example.com/photo_{draw(st.integers(min_value=1, max_value=1000))}.jpg"
    email_verified = draw(st.booleans())
    
    return {
        'userinfo': {
            'email': email,
            'sub': google_id,
            'name': name,
            'picture': picture_url,
            'email_verified': email_verified
        }
    }


@st.composite
def oauth_token_with_id_token(draw):
    """Generate OAuth token data using id_token format"""
    email = draw(valid_email())
    google_id = draw(google_user_id())
    name = draw(st.text(min_size=1, max_size=50, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Pc'))))
    
    return {
        'id_token': {
            'email': email,
            'sub': google_id,
            'name': name
        }
    }


@st.composite
def mock_request(draw):
    """Generate mock FastAPI request objects"""
    user_agent = draw(st.sampled_from([
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
    ]))
    ip_address = draw(st.ip_addresses().map(str))
    
    request = Mock(spec=Request)
    request.headers = {'user-agent': user_agent}
    request.client = Mock()
    request.client.host = ip_address
    
    return request


class TestOAuthAuthenticationProperties:
    """
    Property 2: OAuth Authentication Flow
    For any Google OAuth response, the system should only create sessions 
    for users whose emails are in the allowed users list.
    Validates: Requirements 1.3
    """
    
    @given(oauth_token_data())
    @settings(max_examples=20)
    async def test_oauth_user_creation_and_validation(self, token_data):
        """Test OAuth user creation with valid token data"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                email = token_data['userinfo']['email']
                google_id = token_data['userinfo']['sub']
                name = token_data['userinfo']['name']
                
                # Mock request
                request = Mock(spec=Request)
                
                # Configure OAuth and allow the email
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=token_data)
                        
                        # Allow the email
                        with patch('auth.ALLOWED_EMAILS', [email]):
                            # Test OAuth callback
                            user = await GoogleOAuthService.handle_callback(request, db)
                            
                            # Verify user properties
                            assert user is not None
                            assert user.email == email
                            assert user.google_id == google_id
                            assert user.is_active is True
                            assert user.last_login is not None
                            
                            # Verify user persisted in database
                            db_user = db.query(User).filter(User.email == email).first()
                            assert db_user is not None
                            assert db_user.google_id == google_id
                            assert db_user.is_active is True
                
            finally:
                db.close()
    
    @given(oauth_token_with_id_token())
    @settings(max_examples=20)
    async def test_oauth_id_token_fallback(self, token_data):
        """Test OAuth with id_token format (fallback when userinfo not available)"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                email = token_data['id_token']['email']
                google_id = token_data['id_token']['sub']
                
                request = Mock(spec=Request)
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=token_data)
                        
                        with patch('auth.ALLOWED_EMAILS', [email]):
                            user = await GoogleOAuthService.handle_callback(request, db)
                            
                            assert user is not None
                            assert user.email == email
                            assert user.google_id == google_id
                
            finally:
                db.close()
    
    @given(oauth_token_data())
    @settings(max_examples=20)
    async def test_oauth_unauthorized_email_rejection(self, token_data):
        """Test that OAuth rejects unauthorized emails"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                email = token_data['userinfo']['email']
                different_email = f"different_{email}"
                
                request = Mock(spec=Request)
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=token_data)
                        
                        # Set allowed emails to exclude the test email
                        with patch('auth.ALLOWED_EMAILS', [different_email]):
                            with pytest.raises(AuthenticationError, match="not authorized"):
                                await GoogleOAuthService.handle_callback(request, db)
                
            finally:
                db.close()
    
    @given(oauth_token_data())
    @settings(max_examples=20)
    async def test_oauth_existing_user_update(self, token_data):
        """Test OAuth with existing user updates Google ID"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                email = token_data['userinfo']['email']
                google_id = token_data['userinfo']['sub']
                
                # Create existing user without Google ID
                existing_user = User(
                    email=email,
                    is_active=True
                )
                db.add(existing_user)
                db.commit()
                db.refresh(existing_user)
                original_id = existing_user.id
                
                request = Mock(spec=Request)
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=token_data)
                        
                        with patch('auth.ALLOWED_EMAILS', [email]):
                            user = await GoogleOAuthService.handle_callback(request, db)
                            
                            # Verify same user was updated, not created
                            assert user.id == original_id
                            assert user.google_id == google_id
                            assert user.email == email
                            
                            # Verify only one user exists in database
                            user_count = db.query(User).filter(User.email == email).count()
                            assert user_count == 1
                
            finally:
                db.close()
    
    @given(oauth_token_data())
    @settings(max_examples=20)
    async def test_oauth_reactivates_inactive_user(self, token_data):
        """Test OAuth reactivates inactive users"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                email = token_data['userinfo']['email']
                google_id = token_data['userinfo']['sub']
                
                # Create inactive user
                inactive_user = User(
                    email=email,
                    google_id=google_id,
                    is_active=False
                )
                db.add(inactive_user)
                db.commit()
                db.refresh(inactive_user)
                
                request = Mock(spec=Request)
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=token_data)
                        
                        with patch('auth.ALLOWED_EMAILS', [email]):
                            user = await GoogleOAuthService.handle_callback(request, db)
                            
                            # Verify user was reactivated
                            assert user.is_active is True
                            assert user.last_login is not None
                
            finally:
                db.close()
    
    @given(oauth_token_data())
    @settings(max_examples=20)
    async def test_oauth_admin_assignment(self, token_data):
        """Test OAuth assigns admin status to first allowed email"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                email = token_data['userinfo']['email']
                other_email = f"other_{email}"
                
                request = Mock(spec=Request)
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=token_data)
                        
                        # Test first email gets admin
                        with patch('auth.ALLOWED_EMAILS', [email, other_email]):
                            user = await GoogleOAuthService.handle_callback(request, db)
                            assert user.is_admin is True
                        
                        # Clean up for next test
                        db.delete(user)
                        db.commit()
                        
                        # Test second email doesn't get admin
                        with patch('auth.ALLOWED_EMAILS', [other_email, email]):
                            user = await GoogleOAuthService.handle_callback(request, db)
                            assert user.is_admin is False
                
            finally:
                db.close()
    
    @given(oauth_token_data(), mock_request())
    @settings(max_examples=20)
    async def test_complete_oauth_flow_with_session_creation(self, token_data, request):
        """Test complete OAuth flow including session creation"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                email = token_data['userinfo']['email']
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=token_data)
                        
                        with patch('auth.ALLOWED_EMAILS', [email]):
                            # Test complete OAuth login flow
                            user, session_id = await AuthService.google_login(request, db)
                            
                            # Verify user and session
                            assert user is not None
                            assert user.email == email
                            assert session_id is not None
                            
                            # Verify session in database
                            session = db.query(UserSession).filter(
                                UserSession.id == session_id
                            ).first()
                            assert session is not None
                            assert session.user_id == user.id
                            assert session.is_valid()
                
            finally:
                db.close()


class TestOAuthErrorHandling:
    """Test OAuth error handling properties"""
    
    @given(st.text(min_size=1, max_size=100))
    @settings(max_examples=20)
    async def test_oauth_not_configured_errors(self, random_text):
        """Test OAuth operations fail gracefully when not configured"""
        request = Mock(spec=Request)
        
        with patch('auth.oauth_configured', False):
            with patch('auth.google_oauth', None):
                # Test configuration check
                assert not GoogleOAuthService.is_configured()
                
                # Test authorization URL fails
                with pytest.raises(AuthenticationError, match="not configured"):
                    GoogleOAuthService.get_authorization_url(request)
                
                # Test callback fails
                with test_database() as test_db:
                    db = test_db()
                    try:
                        with pytest.raises(AuthenticationError, match="not configured"):
                            await GoogleOAuthService.handle_callback(request, db)
                    finally:
                        db.close()
    
    @given(oauth_token_data())
    @settings(max_examples=20)
    async def test_oauth_token_without_email(self, token_data):
        """Test OAuth fails when token has no email"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Remove email from token
                token_without_email = token_data.copy()
                if 'email' in token_without_email['userinfo']:
                    del token_without_email['userinfo']['email']
                
                request = Mock(spec=Request)
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        mock_oauth.authorize_access_token = AsyncMock(return_value=token_without_email)
                        
                        with pytest.raises(AuthenticationError, match="No email address"):
                            await GoogleOAuthService.handle_callback(request, db)
                
            finally:
                db.close()
    
    @given(oauth_token_data())
    @settings(max_examples=20)
    async def test_oauth_token_access_failure(self, token_data):
        """Test OAuth handles token access failures"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                request = Mock(spec=Request)
                
                with patch('auth.oauth_configured', True):
                    with patch('auth.google_oauth') as mock_oauth:
                        # Simulate token access failure
                        mock_oauth.authorize_access_token = AsyncMock(side_effect=Exception("Token access failed"))
                        
                        with pytest.raises(AuthenticationError, match="OAuth callback failed"):
                            await GoogleOAuthService.handle_callback(request, db)
                
            finally:
                db.close()


class TestOAuthUserInfoExtraction:
    """Test OAuth user info extraction properties"""
    
    @given(oauth_token_data())
    @settings(max_examples=20)
    def test_user_info_extraction_from_userinfo(self, token_data):
        """Test user info extraction from userinfo field"""
        user_info = GoogleOAuthService.get_oauth_user_info(token_data)
        
        original = token_data['userinfo']
        assert user_info['email'] == original['email']
        assert user_info['google_id'] == original['sub']
        assert user_info['name'] == original['name']
        assert user_info['picture'] == original['picture']
        assert user_info['email_verified'] == original['email_verified']
    
    @given(oauth_token_with_id_token())
    @settings(max_examples=20)
    def test_user_info_extraction_from_id_token(self, token_data):
        """Test user info extraction from id_token fallback"""
        user_info = GoogleOAuthService.get_oauth_user_info(token_data)
        
        original = token_data['id_token']
        assert user_info['email'] == original['email']
        assert user_info['google_id'] == original['sub']
        assert user_info['name'] == original['name']
    
    @given(st.dictionaries(st.text(), st.text(), max_size=5))
    @settings(max_examples=20)
    def test_user_info_extraction_empty_token(self, random_dict):
        """Test user info extraction with empty or invalid tokens"""
        # Test with empty token
        empty_token = {}
        user_info = GoogleOAuthService.get_oauth_user_info(empty_token)
        
        # Should return None values for missing fields
        assert user_info['email'] is None
        assert user_info['google_id'] is None
        assert user_info['name'] == ''
        assert user_info['picture'] == ''
        assert user_info['email_verified'] is False
        
        # Test with random data (no userinfo or id_token)
        user_info = GoogleOAuthService.get_oauth_user_info(random_dict)
        assert user_info['email'] is None
        assert user_info['google_id'] is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])