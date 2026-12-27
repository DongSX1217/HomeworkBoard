"""Backward-compatible import for the Xinhuanet helper.

The implementation moved to :mod:`homeworkboard.services.news` as part of the
package refactor.  Existing scripts may keep importing ``get_xinhuanet``.
"""
from homeworkboard.services.news import fetch_xinhuanet as get_xinhuanet

__all__ = ["get_xinhuanet"]

if __name__ == "__main__":
    print(get_xinhuanet())
