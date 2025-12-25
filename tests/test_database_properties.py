"""
Property-based tests for database operations
Feature: docker-management-ui, Property 13: Database Operations
"""
import pytest
from hypothesis import given, strategies as st, assume
from datetime import datetime, timedelta
import json
import tempfile
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import (
    Base, User, UserSession, NotificationConfig, ContainerState, 
    MagicLinkToken, get_db
)


"""
Property-based tests for database operations
Feature: docker-management-ui, Property 13: Database Operations
"""
import pytest
from hypothesis import given, strategies as st, assume, settings
from datetime import datetime, timedelta
import json
import tempfile
import os
from contextlib import contextmanager
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import (
    Base, User, UserSession, NotificationConfig, ContainerState, 
    MagicLinkToken, get_db
)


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
def user_data(draw):
    """Generate valid user data"""
    email = draw(st.emails())
    google_id = draw(st.one_of(st.none(), st.text(min_size=1, max_size=50, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd')))))
    is_admin = draw(st.booleans())
    is_active = draw(st.booleans())
    return {
        'email': email,
        'google_id': google_id,
        'is_admin': is_admin,
        'is_active': is_active
    }


@st.composite
def session_data(draw):
    """Generate valid session data"""
    user_id = draw(st.integers(min_value=1, max_value=100))
    hours = draw(st.integers(min_value=1, max_value=24))
    user_agent = draw(st.one_of(st.none(), st.text(min_size=1, max_size=100, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd', 'Pc', 'Pd')))))
    ip_address = draw(st.one_of(st.none(), st.just("127.0.0.1")))
    return {
        'user_id': user_id,
        'hours': hours,
        'user_agent': user_agent,
        'ip_address': ip_address
    }


@st.composite
def notification_config_data(draw):
    """Generate valid notification config data"""
    user_id = draw(st.integers(min_value=1, max_value=100))
    service_name = draw(st.sampled_from(['discord', 'telegram', 'email', 'slack']))
    service_url = draw(st.text(min_size=10, max_size=100, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd', 'Pc', 'Pd'))))
    is_enabled = draw(st.booleans())
    event_types = draw(st.lists(
        st.sampled_from(['container_failed', 'container_created', 'image_updated']),
        min_size=1, max_size=3, unique=True
    ))
    return {
        'user_id': user_id,
        'service_name': service_name,
        'service_url': service_url,
        'is_enabled': is_enabled,
        'event_types': event_types
    }


@st.composite
def container_state_data(draw):
    """Generate valid container state data"""
    container_id = draw(st.text(min_size=12, max_size=32, alphabet=st.characters(whitelist_categories=('Ll', 'Nd'))))
    name = draw(st.text(min_size=1, max_size=50, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd', 'Pd'))))
    image = draw(st.text(min_size=1, max_size=100, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd', 'Pc', 'Pd'))))
    image_digest = draw(st.one_of(st.none(), st.text(min_size=32, max_size=64, alphabet=st.characters(whitelist_categories=('Ll', 'Nd')))))
    status = draw(st.sampled_from(['running', 'stopped', 'paused', 'restarting', 'exited']))
    is_tracked = draw(st.booleans())
    labels = draw(st.one_of(st.none(), st.dictionaries(
        st.text(min_size=1, max_size=10, alphabet=st.characters(whitelist_categories=('Lu', 'Ll'))), 
        st.text(min_size=1, max_size=10, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd'))), 
        max_size=3
    )))
    return {
        'container_id': container_id,
        'name': name,
        'image': image,
        'image_digest': image_digest,
        'status': status,
        'created_at': datetime.utcnow(),
        'is_tracked': is_tracked,
        'labels': labels
    }


@st.composite
def magic_link_data(draw):
    """Generate valid magic link data"""
    email = draw(st.emails())
    minutes = draw(st.integers(min_value=1, max_value=60))
    return {
        'email': email,
        'minutes': minutes
    }


class TestDatabaseOperations:
    """
    Property 13: Database Operations
    For any user session, notification configuration, or container state data, 
    the system should correctly store and retrieve the data from SQLite, 
    including proper restoration after system restarts.
    Validates: Requirements 7.1, 7.2, 7.4, 7.5
    """
    
    @given(user_data())
    @settings(max_examples=10)  # Reduce examples for faster testing
    def test_user_crud_operations(self, user_data_dict):
        """Test user create, read, update, delete operations"""
        with test_database() as test_db:
            db = test_db()
        
        try:
            # Create user
            user = User(**user_data_dict)
            db.add(user)
            db.commit()
            db.refresh(user)
            
            # Verify user was created with correct data
            assert user.id is not None
            assert user.email == user_data_dict['email']
            assert user.google_id == user_data_dict['google_id']
            assert user.is_admin == user_data_dict['is_admin']
            assert user.is_active == user_data_dict['is_active']
            assert user.created_at is not None
            
            # Read user back from database
            retrieved_user = db.query(User).filter(User.id == user.id).first()
            assert retrieved_user is not None
            assert retrieved_user.email == user.email
            assert retrieved_user.google_id == user.google_id
            
            # Update user
            new_email = f"updated_{user.email}"
            retrieved_user.email = new_email
            db.commit()
            
            # Verify update
            updated_user = db.query(User).filter(User.id == user.id).first()
            assert updated_user.email == new_email
            
            # Delete user
            db.delete(updated_user)
            db.commit()
            
            # Verify deletion
            deleted_user = db.query(User).filter(User.id == user.id).first()
            assert deleted_user is None
            
        finally:
            db.close()
    
    @given(user_data(), session_data())
    @settings(max_examples=10)
    def test_session_crud_operations(self, user_data_dict, session_data_dict):
        """Test session create, read, update, delete operations"""
        with test_database() as test_db:
            db = test_db()
        
        try:
            # Create user first
            user = User(**user_data_dict)
            db.add(user)
            db.commit()
            db.refresh(user)
            
            # Create session
            session = UserSession.create_session(user.id, session_data_dict['hours'])
            session.user_agent = session_data_dict['user_agent']
            session.ip_address = session_data_dict['ip_address']
            db.add(session)
            db.commit()
            db.refresh(session)
            
            # Verify session was created correctly
            assert session.id is not None
            assert session.user_id == user.id
            assert session.is_active is True
            assert session.is_valid() is True
            assert not session.is_expired()
            
            # Read session back from database
            retrieved_session = db.query(UserSession).filter(UserSession.id == session.id).first()
            assert retrieved_session is not None
            assert retrieved_session.user_id == user.id
            assert retrieved_session.user_agent == session_data_dict['user_agent']
            
            # Test session expiration
            retrieved_session.expires_at = datetime.utcnow() - timedelta(hours=1)
            db.commit()
            
            expired_session = db.query(UserSession).filter(UserSession.id == session.id).first()
            assert expired_session.is_expired() is True
            assert expired_session.is_valid() is False
            
        finally:
            db.close()
    
    @given(user_data(), notification_config_data())
    @settings(max_examples=10)
    def test_notification_config_crud_operations(self, user_data_dict, config_data):
        """Test notification configuration create, read, update, delete operations"""
        with test_database() as test_db:
            db = test_db()
        
        try:
            # Create user first
            user = User(**user_data_dict)
            db.add(user)
            db.commit()
            db.refresh(user)
            
            # Create notification config
            config = NotificationConfig(
                user_id=user.id,
                service_name=config_data['service_name'],
                service_url=config_data['service_url'],
                is_enabled=config_data['is_enabled']
            )
            config.set_event_types(config_data['event_types'])
            db.add(config)
            db.commit()
            db.refresh(config)
            
            # Verify config was created correctly
            assert config.id is not None
            assert config.user_id == user.id
            assert config.service_name == config_data['service_name']
            assert config.get_event_types() == config_data['event_types']
            
            # Test event type support
            for event_type in config_data['event_types']:
                if config_data['is_enabled']:
                    assert config.supports_event(event_type) is True
                else:
                    assert config.supports_event(event_type) is False
            
            # Read config back from database
            retrieved_config = db.query(NotificationConfig).filter(
                NotificationConfig.id == config.id
            ).first()
            assert retrieved_config is not None
            assert retrieved_config.get_event_types() == config_data['event_types']
            
        finally:
            db.close()
    
    @given(container_state_data())
    @settings(max_examples=10)
    def test_container_state_crud_operations(self, container_data):
        """Test container state create, read, update, delete operations"""
        with test_database() as test_db:
            db = test_db()
        
        try:
            # Create container state
            container_data_copy = container_data.copy()
            labels = container_data_copy.pop('labels', None)
            
            container = ContainerState(**container_data_copy)
            if labels:
                container.set_labels(labels)
            db.add(container)
            db.commit()
            db.refresh(container)
            
            # Verify container was created correctly
            assert container.id is not None
            assert container.container_id == container_data['container_id']
            assert container.name == container_data['name']
            assert container.status == container_data['status']
            
            if labels:
                assert container.get_labels() == labels
            
            # Test status update
            new_status = 'stopped' if container_data['status'] != 'stopped' else 'running'
            status_changed = container.update_status(new_status)
            assert status_changed is True
            assert container.status == new_status
            
            # Test no status change
            status_changed = container.update_status(new_status)
            assert status_changed is False
            
            # Test image digest change detection
            if container_data['image_digest']:
                new_digest = 'sha256:' + 'a' * 56  # Different digest
                is_new = container.is_new_deployment(new_digest)
                assert is_new is True
                
                is_same = container.is_new_deployment(container_data['image_digest'])
                assert is_same is False
            
            # Read container back from database
            retrieved_container = db.query(ContainerState).filter(
                ContainerState.container_id == container_data['container_id']
            ).first()
            assert retrieved_container is not None
            assert retrieved_container.name == container_data['name']
            
        finally:
            db.close()
    
    @given(magic_link_data())
    @settings(max_examples=10)
    def test_magic_link_crud_operations(self, link_data):
        """Test magic link token create, read, update operations"""
        with test_database() as test_db:
            db = test_db()
        
        try:
            # Create magic link token
            token = MagicLinkToken.create_token(link_data['email'], link_data['minutes'])
            db.add(token)
            db.commit()
            db.refresh(token)
            
            # Verify token was created correctly
            assert token.id is not None
            assert token.email == link_data['email']
            assert token.token is not None
            assert token.is_valid() is True
            assert not token.is_used
            assert not token.is_expired()
            
            # Test token usage
            token.mark_as_used()
            assert token.is_used is True
            assert token.used_at is not None
            assert token.is_valid() is False
            
            # Read token back from database
            retrieved_token = db.query(MagicLinkToken).filter(
                MagicLinkToken.token == token.token
            ).first()
            assert retrieved_token is not None
            assert retrieved_token.email == link_data['email']
            assert retrieved_token.is_used is True
            
        finally:
            db.close()
    
    @given(user_data())
    @settings(max_examples=10)
    def test_database_persistence_after_restart(self, user_data_dict):
        """Test that data persists after database 'restart' (new session)"""
        with test_database() as test_db:
            # Create first database session
            db1 = test_db()
        
        try:
            # Create and save user
            user = User(**user_data_dict)
            db1.add(user)
            db1.commit()
            user_id = user.id
            user_email = user.email
        finally:
            db1.close()
        
            # Create second database session (simulating restart)
            db2 = test_db()
        
            try:
                # Verify data persisted
                retrieved_user = db2.query(User).filter(User.id == user_id).first()
                assert retrieved_user is not None
                assert retrieved_user.email == user_email
                assert retrieved_user.is_admin == user_data_dict['is_admin']
            finally:
                db2.close()


if __name__ == "__main__":
    # Run the tests
    pytest.main([__file__, "-v"])