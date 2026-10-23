from unittest.mock import Mock, call
import pytest
from macos_build import sign_with_retry


def test_timestamp_failure_retries_same_file_and_identity():
    sign=Mock(side_effect=[SystemError('A timestamp was expected but was not found.'),None])
    sleep=Mock()
    sign_with_retry(sign,'/tmp/_sha1.so','Developer ID Application: Example',deep=True,sleep=sleep)
    assert sign.call_args_list == [call('/tmp/_sha1.so','Developer ID Application: Example',None,deep=True)]*2
    sleep.assert_called_once_with(3)


def test_permanent_error_never_retries():
    sign=Mock(side_effect=SystemError('The specified item could not be found in the keychain.'))
    sleep=Mock()
    with pytest.raises(SystemError):
        sign_with_retry(sign,'/tmp/file','Developer ID Application: Example',sleep=sleep)
    assert sign.call_count==1
    sleep.assert_not_called()


def test_timestamp_retries_are_bounded():
    sign=Mock(side_effect=SystemError('A timestamp was expected but was not found.'))
    sleep=Mock()
    with pytest.raises(SystemError):
        sign_with_retry(sign,'/tmp/file','Developer ID Application: Example',sleep=sleep)
    assert sign.call_count==4
    assert sleep.call_args_list==[call(3),call(6),call(12)]
