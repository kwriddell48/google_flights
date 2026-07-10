#!/usr/bin/env python3
# create htttp server for file downloads

import http.server
import os
import socketserver
import sys

PORT = 18000


def run():
    handler = http.server.SimpleHTTPRequestHandler
    httpd = socketserver.TCPServer(("", PORT), handler)

    print("serving at port", PORT)
    httpd.serve_forever()


if __name__ == '__main__':
    # First argument is the directory to serve files from
    try: 
        os.chdir(sys.argv[1])
    except:
        os.chdir(os.getcwd()+"\lib")
        i=1
    print(os.getcwd())
    run()