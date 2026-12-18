"""Comic Reader launcher:  python main.py [comic file or folder]"""
import sys

from comic_reader.app import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
