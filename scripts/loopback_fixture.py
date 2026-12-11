from socketserver import TCPServer
from wsgiref.simple_server import WSGIServer, make_server


class LoopbackServer(WSGIServer):
    def server_bind(self):
        TCPServer.server_bind(self)
        # A numeric bind needs no reverse DNS. HTTPServer otherwise resolves it before serving.
        self.server_name, self.server_port = self.server_address
        self.setup_environ()


def fixture_server(app):
    return make_server("127.0.0.1", 0, app, server_class=LoopbackServer)
