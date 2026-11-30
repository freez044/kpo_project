from enum import Enum


class TaskSource(str, Enum):
    MANUAL = 'MANUAL'
    AI = 'AI'
    ORIOKS = 'ORIOKS'
