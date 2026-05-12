from abc import ABC, abstractmethod


class Skill(ABC):

    name = "base"
    description = "base skill"

    @abstractmethod
    def run(self, *args, **kwargs):
        pass