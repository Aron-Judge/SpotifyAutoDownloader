# Spotify Auto Downloader

Spotify Auto Downloader is a Python application that automates downloading tracks from Spotify playlists by matching songs against YouTube sources and downloading the closest available result.

## Project Status

This project is currently under active development.

Features and functionality may change, and some edge cases may not yet be fully handled. The project is being continuously improved as new issues and requirements are identified.

## Overview

The application allows users to provide Spotify playlists and automatically download matching tracks from YouTube sources using SpotDL and related tooling.

The goal is to simplify playlist downloading while providing an easy-to-use interface for managing downloads and tracking progress.

## Important Note

This application does not download audio directly from Spotify.

Spotify is used only as a source of song and playlist metadata. Audio is obtained by matching tracks against available YouTube sources.

Because song matching relies on metadata and YouTube search results, downloaded tracks may occasionally differ from the intended version. For example:

- Live performances
- Remixes
- Cover versions
- Alternate releases

Users should review downloaded content when accuracy is important.

## Features

- Spotify playlist support
- Automated download management
- YouTube-based track matching
- Download progress tracking
- Playlist file support
- Batch downloading
- Graphical user interface
- Configurable download settings

## Technologies Used

- Python
- SpotDL
- yt-dlp
- Tkinter
- Git & GitHub

## What I Learned

Developing this project provided experience with:

- Python application development
- API integration
- File management and automation
- Error handling and debugging
- User interface development
- Managing external command-line tools
- Git and GitHub workflows

## Future Improvements

- Improved track matching accuracy
- Additional configuration options
- Better download management
- Enhanced user interface
- Expanded metadata
